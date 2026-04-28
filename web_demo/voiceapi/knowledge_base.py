from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Dict, List, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

try:
    import chromadb
    from chromadb.config import Settings
except Exception:
    chromadb = None
    Settings = None

try:
    from .llm import get_embedding, get_runtime_status as get_llm_runtime_status
except ImportError:
    from llm import get_embedding, get_runtime_status as get_llm_runtime_status

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf"}


def _utc_isoformat(*, timespec: str = "seconds") -> str:
    return datetime.now(UTC).isoformat(timespec=timespec)


@dataclass
class DocumentChunk:
    chunk_id: str
    doc_id: str
    content: str
    metadata: dict
    score: float = 0.0


class TextSplitter:
    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 60):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]

    def split(self, text: str) -> List[str]:
        return [chunk.strip() for chunk in self._split_recursive(text, self.separators) if chunk.strip()]

    def _split_recursive(self, text: str, separators: List[str]) -> List[str]:
        if not separators:
            step = max(1, self.chunk_size - self.chunk_overlap)
            return [text[i : i + self.chunk_size] for i in range(0, len(text), step)]

        sep = separators[0]
        remaining = separators[1:]

        if sep == "":
            return self._split_recursive(text, remaining)

        parts = text.split(sep)
        chunks: List[str] = []
        current = ""

        for part in parts:
            candidate = current + (sep if current else "") + part
            if len(candidate) <= self.chunk_size:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                if len(part) > self.chunk_size:
                    chunks.extend(self._split_recursive(part, remaining))
                    current = ""
                else:
                    current = part

        if current:
            chunks.append(current)
        return chunks


class DocumentLoader:
    @staticmethod
    def load(file_path: Path) -> str:
        suffix = file_path.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"暂不支持的文件类型: {suffix}")
        if suffix == ".pdf":
            return DocumentLoader._load_pdf(file_path)
        return DocumentLoader._load_text(file_path)

    @staticmethod
    def _load_pdf(file_path: Path) -> str:
        if PdfReader is None:
            raise ValueError("当前环境缺少 pypdf，无法读取 PDF。")
        try:
            reader = PdfReader(str(file_path))
        except Exception as exc:
            raise ValueError("PDF 解析失败，请检查文件是否损坏、加密或不含可提取文本。") from exc
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        if not text.strip():
            raise ValueError("PDF 解析失败，未提取到可用文本。")
        return text

    @staticmethod
    def _load_text(file_path: Path) -> str:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        if not text.strip():
            raise ValueError("文档内容为空或无法提取可用文本。")
        return text


class KnowledgeBase:
    def __init__(self, persist_dir: Optional[str] = None):
        base_dir = persist_dir or os.getenv("KB_PERSIST_DIR", "./kb_data")
        self.persist_dir = Path(base_dir).resolve()
        self.upload_dir = self.persist_dir / "uploads"
        self.manifest_path = self.persist_dir / "manifest.json"
        self.chunk_cache_path = self.persist_dir / "chunk_cache.json"
        self.collection_name = "teaching_materials"
        self.loader = DocumentLoader()
        self.splitter = TextSplitter()
        self.records: Dict[str, dict] = {}
        self.chunks: List[DocumentChunk] = []
        self.doc_chunks: Dict[str, List[DocumentChunk]] = {}
        self.chunk_cache_entries: Dict[str, dict] = {}
        # Use character n-grams so Chinese教材内容在无分词依赖时也能稳定召回。
        self.vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 4),
            lowercase=False,
        )
        self.chunk_matrix = None
        self.backend = "tfidf"
        self.reason = ""
        self.client = None
        self.collection = None

        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        self._load_manifest()
        self._init_backend()
        self._rebuild_indices()

    def _load_manifest(self) -> None:
        if not self.manifest_path.exists():
            return
        try:
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in payload.get("documents", []):
            self.records[item["doc_id"]] = item

    def _persist_manifest(self) -> None:
        payload = {
            "documents": list(self.records.values()),
            "updated_at": _utc_isoformat(),
        }
        self.manifest_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_chunk_cache(self) -> Dict[str, dict]:
        if not self.chunk_cache_path.exists():
            return {}
        try:
            payload = json.loads(self.chunk_cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        documents = payload.get("documents", {})
        return documents if isinstance(documents, dict) else {}

    def _persist_chunk_cache(self) -> None:
        payload = {
            "version": 1,
            "documents": self.chunk_cache_entries,
            "updated_at": _utc_isoformat(),
        }
        self.chunk_cache_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _get_file_signature(self, file_path: Path) -> Optional[dict]:
        if not file_path.exists():
            return None
        stat = file_path.stat()
        return {
            "file_path": str(file_path.resolve()),
            "file_size": stat.st_size,
            "file_mtime_ns": stat.st_mtime_ns,
        }

    def _serialize_chunks(self, chunks: List[DocumentChunk]) -> List[dict]:
        return [
            {
                "chunk_id": chunk.chunk_id,
                "doc_id": chunk.doc_id,
                "content": chunk.content,
                "metadata": chunk.metadata,
            }
            for chunk in chunks
        ]

    def _deserialize_chunks(self, items: List[dict]) -> List[DocumentChunk]:
        chunks: List[DocumentChunk] = []
        for item in items:
            content = str(item.get("content", "")).strip()
            if not content:
                continue
            chunks.append(
                DocumentChunk(
                    chunk_id=item.get("chunk_id", ""),
                    doc_id=item.get("doc_id", ""),
                    content=content,
                    metadata=item.get("metadata", {}) or {},
                )
            )
        return chunks

    def _build_chunk_cache_entry(self, record: dict, chunks: List[DocumentChunk]) -> Optional[dict]:
        file_path = Path(record["file_path"])
        signature = self._get_file_signature(file_path)
        if signature is None:
            return None
        return {
            "file_name": record.get("file_name", file_path.name),
            "signature": signature,
            "chunks": self._serialize_chunks(chunks),
        }

    def _cache_entry_matches_record(self, entry: Optional[dict], record: dict) -> bool:
        if not entry:
            return False
        cached_signature = entry.get("signature")
        if not isinstance(cached_signature, dict):
            return False
        current_signature = self._get_file_signature(Path(record["file_path"]))
        if current_signature is None:
            return False
        return cached_signature == current_signature and bool(entry.get("chunks"))

    def _init_backend(self) -> None:
        llm_runtime = get_llm_runtime_status()
        embedding_available = bool(llm_runtime.get("embedding_available"))

        if chromadb is None:
            self.backend = "tfidf"
            self.reason = "chromadb 未安装，使用 TF-IDF 回退索引。"
            return

        if not embedding_available:
            self.backend = "tfidf"
            self.reason = "当前没有可用 embedding provider，使用 TF-IDF 回退索引。"
            return

        try:
            chroma_path = self.persist_dir / "chroma"
            self.client = chromadb.PersistentClient(
                path=str(chroma_path),
                settings=Settings(anonymized_telemetry=False),
            )
            self.collection = self.client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            self.backend = "chroma"
            self.reason = ""
        except Exception as exc:
            self.backend = "tfidf"
            self.reason = f"chroma 初始化失败，使用 TF-IDF 回退索引: {exc}"

    def _rebuild_indices(self) -> None:
        self.chunks = []
        self.doc_chunks = {}
        existing_cache = self._load_chunk_cache()
        rebuilt_cache: Dict[str, dict] = {}
        for doc_id, record in self.records.items():
            file_path = Path(record["file_path"])
            if not file_path.exists():
                continue
            cached_entry = existing_cache.get(doc_id)
            if self._cache_entry_matches_record(cached_entry, record):
                cached_chunks = self._deserialize_chunks(cached_entry.get("chunks", []))
                if cached_chunks:
                    self.doc_chunks[doc_id] = cached_chunks
                    rebuilt_cache[doc_id] = cached_entry
                    continue
            try:
                text = self.loader.load(file_path)
            except Exception:
                continue
            doc_chunks = self._build_chunks(
                doc_id=doc_id,
                text=text,
                metadata=record.get("metadata", {}),
                file_name=record.get("file_name", file_path.name),
            )
            self.doc_chunks[doc_id] = doc_chunks
            cache_entry = self._build_chunk_cache_entry(record, doc_chunks)
            if cache_entry is not None:
                rebuilt_cache[doc_id] = cache_entry

        self.chunk_cache_entries = rebuilt_cache
        self._refresh_chunk_cache()

        self._rebuild_tfidf_index()
        if self.backend == "chroma":
            self._rebuild_chroma_index()
        if rebuilt_cache != existing_cache:
            self._persist_chunk_cache()

    def _refresh_chunk_cache(self) -> None:
        self.chunks = []
        for doc_id in self.records.keys():
            self.chunks.extend(self.doc_chunks.get(doc_id, []))

    def _rebuild_tfidf_index(self) -> None:
        if not self.chunks:
            self.chunk_matrix = None
            return
        documents = [chunk.content for chunk in self.chunks]
        self.chunk_matrix = self.vectorizer.fit_transform(documents)

    def _rebuild_chroma_index(self) -> None:
        if self.collection is None:
            return
        try:
            existing = self.collection.get()
            existing_ids = existing.get("ids", [])
            if existing_ids:
                self.collection.delete(ids=existing_ids)
        except Exception:
            pass

        self._add_chunks_to_chroma(self.chunks)

    def _add_chunks_to_chroma(self, chunks: List[DocumentChunk]) -> None:
        if self.collection is None or not chunks:
            return

        for chunk in chunks:
            embedding = get_embedding(chunk.content)
            if not embedding:
                self.backend = "tfidf"
                self.reason = "embedding 获取失败，切回 TF-IDF 检索。"
                self.collection = None
                return
            self.collection.add(
                ids=[chunk.chunk_id],
                documents=[chunk.content],
                embeddings=[embedding],
                metadatas=[chunk.metadata],
            )

    def _delete_chunks_from_chroma(self, chunks: List[DocumentChunk]) -> None:
        if self.collection is None or not chunks:
            return

        chunk_ids = [chunk.chunk_id for chunk in chunks]
        try:
            self.collection.delete(ids=chunk_ids)
        except Exception:
            pass

    def _build_chunks(
        self, doc_id: str, text: str, metadata: dict, file_name: str
    ) -> List[DocumentChunk]:
        chunks = []
        for index, content in enumerate(self.splitter.split(text)):
            chunk_id = f"{doc_id}_{index}"
            chunk_metadata = {
                "doc_id": doc_id,
                "source": file_name,
                "chunk_index": index,
                **metadata,
            }
            chunks.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    doc_id=doc_id,
                    content=content,
                    metadata=chunk_metadata,
                )
            )
        return chunks

    def add_uploaded_file(
        self, file_name: str, raw_bytes: bytes, metadata: Optional[dict] = None
    ) -> dict:
        metadata = {key: value for key, value in (metadata or {}).items() if value}
        if not raw_bytes:
            raise ValueError("上传文件为空，请重新选择文件。")
        safe_name = Path(file_name).name
        suffix = Path(safe_name).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"暂不支持的文件类型: {suffix}")

        doc_seed = f"{safe_name}:{len(raw_bytes)}:{_utc_isoformat(timespec='microseconds')}"
        doc_id = hashlib.md5(doc_seed.encode("utf-8")).hexdigest()[:8]
        stored_path = self.upload_dir / f"{doc_id}{suffix}"
        stored_path.write_bytes(raw_bytes)

        record = None
        doc_chunks: List[DocumentChunk] = []
        try:
            text = self.loader.load(stored_path)
            doc_chunks = self._build_chunks(
                doc_id=doc_id,
                text=text,
                metadata=metadata,
                file_name=safe_name,
            )
            record = {
                "doc_id": doc_id,
                "file_name": safe_name,
                "file_path": str(stored_path),
                "metadata": metadata,
                "chunks": len(doc_chunks),
                "characters": len(text),
                "indexed_at": _utc_isoformat(),
            }
            self.records[doc_id] = record
            self.doc_chunks[doc_id] = doc_chunks
            cache_entry = self._build_chunk_cache_entry(record, doc_chunks)
            if cache_entry is not None:
                self.chunk_cache_entries[doc_id] = cache_entry
            self._refresh_chunk_cache()
            self._rebuild_tfidf_index()
            if self.backend == "chroma":
                self._add_chunks_to_chroma(doc_chunks)
            self._persist_manifest()
            self._persist_chunk_cache()
            return record
        except Exception:
            if record is not None:
                self.records.pop(doc_id, None)
                self.doc_chunks.pop(doc_id, None)
                self.chunk_cache_entries.pop(doc_id, None)
                self._delete_chunks_from_chroma(doc_chunks)
                try:
                    self._refresh_chunk_cache()
                    self._rebuild_tfidf_index()
                except Exception:
                    pass
                try:
                    self._persist_manifest()
                except Exception:
                    pass
                try:
                    self._persist_chunk_cache()
                except Exception:
                    pass
            if stored_path.exists():
                try:
                    stored_path.unlink()
                except OSError:
                    pass
            raise

    def list_documents(self) -> List[dict]:
        return sorted(
            self.records.values(),
            key=lambda item: item.get("indexed_at", ""),
            reverse=True,
        )

    def remove_document(self, doc_id: str) -> None:
        record = self.records.pop(doc_id, None)
        if record is None:
            raise ValueError("文档不存在。")
        doc_chunks = self.doc_chunks.pop(doc_id, [])
        self.chunk_cache_entries.pop(doc_id, None)
        self._delete_chunks_from_chroma(doc_chunks)
        file_path = Path(record["file_path"])
        if file_path.exists():
            file_path.unlink()
        self._refresh_chunk_cache()
        self._rebuild_tfidf_index()
        self._persist_manifest()
        self._persist_chunk_cache()

    def search(
        self, query: str, top_k: int = 3, filters: Optional[dict] = None
    ) -> List[DocumentChunk]:
        filters = {key: value for key, value in (filters or {}).items() if value}
        if self.backend == "chroma" and self.collection is not None:
            embedding = get_embedding(query)
            if embedding:
                return self._search_chroma(query_embedding=embedding, top_k=top_k, filters=filters)
        return self._search_tfidf(query=query, top_k=top_k, filters=filters)

    def _search_tfidf(
        self, query: str, top_k: int = 3, filters: Optional[dict] = None
    ) -> List[DocumentChunk]:
        if not self.chunks or self.chunk_matrix is None:
            return []
        query_vector = self.vectorizer.transform([query])
        similarities = cosine_similarity(query_vector, self.chunk_matrix).flatten()
        ranked_indices = similarities.argsort()[::-1]

        results: List[DocumentChunk] = []
        for index in ranked_indices:
            chunk = self.chunks[int(index)]
            if filters and not _metadata_matches(chunk.metadata, filters):
                continue
            score = float(similarities[int(index)])
            if score <= 0:
                continue
            results.append(
                DocumentChunk(
                    chunk_id=chunk.chunk_id,
                    doc_id=chunk.doc_id,
                    content=chunk.content,
                    metadata=chunk.metadata,
                    score=score,
                )
            )
            if len(results) >= top_k:
                break
        return results

    def _search_chroma(
        self, query_embedding: List[float], top_k: int = 3, filters: Optional[dict] = None
    ) -> List[DocumentChunk]:
        where = filters or None
        response = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        results: List[DocumentChunk] = []
        ids = response.get("ids", [[]])[0]
        documents = response.get("documents", [[]])[0]
        metadatas = response.get("metadatas", [[]])[0]
        distances = response.get("distances", [[]])[0]

        for chunk_id, content, metadata, distance in zip(ids, documents, metadatas, distances):
            results.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    doc_id=metadata.get("doc_id", ""),
                    content=content,
                    metadata=metadata,
                    score=max(0.0, 1 - float(distance)),
                )
            )
        return results

    def get_runtime_status(self) -> dict:
        return {
            "ready": True,
            "backend": self.backend,
            "reason": self.reason,
            "pdf_supported": PdfReader is not None,
            "documents": len(self.records),
        }


def _metadata_matches(metadata: dict, filters: dict) -> bool:
    for key, value in filters.items():
        if str(metadata.get(key, "")).strip() != str(value).strip():
            return False
    return True


def format_knowledge_context(chunks: List[DocumentChunk]) -> str:
    if not chunks:
        return ""
    sections = []
    for index, chunk in enumerate(chunks, start=1):
        source = chunk.metadata.get("source", "未命名资料")
        tag = chunk.metadata.get("tag", "")
        tag_text = f"｜标签：{tag}" if tag else ""
        sections.append(f"{index}. 来源：{source}{tag_text}\n{chunk.content}")
    return "\n\n".join(sections)


def summarize_sources(chunks: List[DocumentChunk]) -> List[dict]:
    sources = []
    seen = set()
    for chunk in chunks:
        key = (chunk.doc_id, chunk.metadata.get("source", ""))
        if key in seen:
            continue
        seen.add(key)
        sources.append(
            {
                "doc_id": chunk.doc_id,
                "file_name": chunk.metadata.get("source", ""),
                "tag": chunk.metadata.get("tag", ""),
                "score": round(chunk.score, 4),
            }
        )
    return sources


_kb_instance: Optional[KnowledgeBase] = None


def get_kb(persist_dir: Optional[str] = None) -> KnowledgeBase:
    global _kb_instance
    if _kb_instance is None:
        _kb_instance = KnowledgeBase(persist_dir=persist_dir)
    return _kb_instance
