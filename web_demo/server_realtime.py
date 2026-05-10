import argparse
import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

try:
    from .voiceapi.knowledge_base import format_knowledge_context, get_kb, summarize_sources
    from .voiceapi.llm import (
        TEACHING_PERSONAS,
        create_session,
        delete_session,
        get_session_detail,
        list_sessions,
        llm_stream,
        reset_session,
    )
    from .voiceapi.runtime import build_health_status, build_runtime_status
    from .voiceapi.runtime_state import (
        begin_runtime_turn,
        end_runtime_turn,
        initialize_runtime_state,
        mark_runtime_llm_first_chunk,
        mark_runtime_tts_first_audio,
        record_runtime_error,
        record_runtime_event,
        record_runtime_warning,
        shutdown_runtime_state,
    )
    from .voiceapi.speech import (
        ASRResult,
        cleanup_speech,
        get_speech_runtime_status,
        initialize_speech,
        set_last_tts_error,
        start_managed_asr_stream,
        synthesize_speech,
    )
    from .voiceapi.user_config import (
        apply_saved_user_config_to_environment,
        build_frontend_runtime_config,
        build_user_config_payload,
        save_user_config,
    )
except ImportError:
    from voiceapi.knowledge_base import format_knowledge_context, get_kb, summarize_sources
    from voiceapi.llm import (
        TEACHING_PERSONAS,
        create_session,
        delete_session,
        get_session_detail,
        list_sessions,
        llm_stream,
        reset_session,
    )
    from voiceapi.runtime import build_health_status, build_runtime_status
    from voiceapi.runtime_state import (
        begin_runtime_turn,
        end_runtime_turn,
        initialize_runtime_state,
        mark_runtime_llm_first_chunk,
        mark_runtime_tts_first_audio,
        record_runtime_error,
        record_runtime_event,
        record_runtime_warning,
        shutdown_runtime_state,
    )
    from voiceapi.speech import (
        ASRResult,
        cleanup_speech,
        get_speech_runtime_status,
        initialize_speech,
        set_last_tts_error,
        start_managed_asr_stream,
        synthesize_speech,
    )
    from voiceapi.user_config import (
        apply_saved_user_config_to_environment,
        build_frontend_runtime_config,
        build_user_config_payload,
        save_user_config,
    )


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
PROJECT_DIR = APP_DIR.parent


def discover_models_root() -> str:
    env_models_root = os.getenv("MODELS_ROOT", "").strip()
    if env_models_root:
        return env_models_root

    for candidate in [PROJECT_DIR / "models", APP_DIR / "models", Path.cwd() / "models"]:
        if candidate.is_dir():
            return str(candidate)
    return str(PROJECT_DIR / "models")


def build_default_args():
    return argparse.Namespace(
        port=8888,
        addr="0.0.0.0",
        asr_provider="cpu",
        tts_provider="cpu",
        threads=2,
        models_root=discover_models_root(),
        asr_model="zipformer-bilingual",
        asr_lang="zh",
        tts_model="sherpa-onnx-vits-zh-ll",
    )


args = build_default_args()
STREAM_END = object()
PIPELINE_END = object()
SYNC_STREAM_CHUNK = "chunk"
SYNC_STREAM_ERROR = "error"
SYNC_STREAM_DONE = "done"
STREAMING_STRATEGY = "pipeline"
DEFAULT_KB_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_PIPELINE_SENTENCE_QUEUE_SIZE = 24
DEFAULT_PIPELINE_PAYLOAD_QUEUE_SIZE = 24
DEFAULT_TTS_TIMEOUT_SECONDS = 15.0
DEFAULT_VOICE_SPEED = 1.0
DEFAULT_VOICE_ID = 0
SUPPORTED_INPUT_MODES = {"text"}

PUNCTUATION_SET = {
    "，",
    "。",
    "！",
    "？",
    "；",
    "：",
    "、",
    "（",
    "）",
    "【",
    "】",
    "“",
    "”",
    ",",
    ".",
    "!",
    "?",
    ";",
    ":",
    "(",
    ")",
    "[",
    "]",
    '"',
    "'",
}


def read_positive_int_env(env_name: str, default: int) -> int:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return default
    try:
        value = int(raw_value)
    except ValueError:
        return default
    return value if value > 0 else default


def read_positive_float_env(env_name: str, default: float) -> float:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return default
    try:
        value = float(raw_value)
    except ValueError:
        return default
    return value if value > 0 else default


def normalize_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    return default


def normalize_voice_speed(value) -> float:
    if value in {"", None}:
        return DEFAULT_VOICE_SPEED
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("voice_speed 必须是数字。") from exc
    if parsed <= 0:
        raise ValueError("voice_speed 必须大于 0。")
    return parsed


def normalize_voice_id(value) -> int:
    if value in {"", None}:
        return DEFAULT_VOICE_ID
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("voice_id 必须是整数。") from exc
    if parsed < 0:
        raise ValueError("voice_id 不能小于 0。")
    return parsed


def normalize_prompt(value) -> str:
    prompt = str(value or "").strip()
    if not prompt:
        raise ValueError("prompt 不能为空。")
    return prompt


def normalize_input_mode(value) -> str:
    input_mode = str(value or "").strip().lower()
    if not input_mode:
        raise ValueError("input_mode 不能为空。")
    if input_mode not in SUPPORTED_INPUT_MODES:
        supported = ", ".join(sorted(SUPPORTED_INPUT_MODES))
        raise ValueError(f"当前仅支持以下输入模式：{supported}。")
    return input_mode


def build_knowledge_filters(body: dict) -> dict:
    return {
        "tag": str(body.get("knowledge_tag", "") or "").strip(),
        "subject": str(body.get("knowledge_subject", "") or "").strip(),
        "grade": str(body.get("knowledge_grade", "") or "").strip(),
        "chapter": str(body.get("knowledge_chapter", "") or "").strip(),
    }


async def read_json_object(request: Request, *, strict: bool = True) -> dict:
    try:
        payload = await request.json()
    except Exception as exc:
        if strict:
            raise ValueError("请求体必须是合法的 JSON 对象。") from exc
        return {}

    if payload is None:
        return {}
    if not isinstance(payload, dict):
        if strict:
            raise ValueError("请求体必须是 JSON 对象。")
        return {}
    return payload


def parse_stream_request_body(body: dict) -> dict:
    input_mode = normalize_input_mode(body.get("input_mode"))
    return {
        "input_mode": input_mode,
        "prompt": normalize_prompt(body.get("prompt", "")),
        "voice_speed": normalize_voice_speed(body.get("voice_speed", DEFAULT_VOICE_SPEED)),
        "voice_id": normalize_voice_id(body.get("voice_id", DEFAULT_VOICE_ID)),
        "session_id": str(body.get("session_id", "") or "").strip() or None,
        "persona": str(body.get("persona", "default") or "default").strip() or "default",
        "teaching_mode": normalize_bool(body.get("teaching_mode", False)),
        "use_knowledge": normalize_bool(body.get("use_knowledge", False)),
        "knowledge_filters": build_knowledge_filters(body),
    }


MAX_KB_UPLOAD_BYTES = read_positive_int_env("KB_MAX_UPLOAD_BYTES", DEFAULT_KB_UPLOAD_BYTES)
PIPELINE_SENTENCE_QUEUE_MAXSIZE = read_positive_int_env(
    "PIPELINE_SENTENCE_QUEUE_MAXSIZE",
    DEFAULT_PIPELINE_SENTENCE_QUEUE_SIZE,
)
PIPELINE_PAYLOAD_QUEUE_MAXSIZE = read_positive_int_env(
    "PIPELINE_PAYLOAD_QUEUE_MAXSIZE",
    DEFAULT_PIPELINE_PAYLOAD_QUEUE_SIZE,
)
TTS_SENTENCE_TIMEOUT_SECONDS = read_positive_float_env(
    "TTS_SENTENCE_TIMEOUT_SECONDS",
    DEFAULT_TTS_TIMEOUT_SECONDS,
)


def refresh_user_runtime_config(*, force_reload: bool = False) -> dict:
    config = apply_saved_user_config_to_environment(force_reload=force_reload)
    initialize_speech(args)
    return config


@dataclass
class PipelinePayload:
    text: str
    audio: str
    endpoint: bool = False
    sources: list | None = None

    def to_dict(self, session_id: str) -> dict:
        payload = {
            "text": self.text,
            "audio": self.audio,
            "endpoint": self.endpoint,
            "session_id": session_id,
        }
        if self.sources is not None:
            payload["sources"] = self.sources
        return payload


@asynccontextmanager
async def lifespan(app: FastAPI):
    refresh_user_runtime_config(force_reload=True)
    initialize_runtime_state()
    print("语音服务正在初始化，请稍等")
    get_kb()
    runtime = build_runtime_status()
    record_runtime_event(
        "runtime.startup",
        "试点实时服务已完成初始化",
        llm_mode=runtime["llm_mode"],
        llm_source=runtime["llm_source"],
        asr_mode=runtime["asr_mode"],
        tts_mode=runtime["tts_mode"],
        session_persistence=runtime["session_persistence"],
        log_path=runtime["log_path"],
    )
    try:
        yield
    finally:
        cleanup_speech()
        shutdown_runtime_state()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/frontend/config")
async def get_frontend_config(request: Request):
    return build_frontend_runtime_config(str(request.base_url))


@app.get("/user/config")
async def get_user_config(request: Request):
    return build_user_config_payload(str(request.base_url))


@app.post("/user/config")
async def save_demo_user_config(request: Request):
    try:
        body = await read_json_object(request, strict=True)
        save_user_config(body)
        refresh_user_runtime_config(force_reload=True)
        record_runtime_event(
            "user_config.updated",
            "前端配置面板已保存新的本地配置",
            config_path=build_user_config_payload().get("config_path", ""),
        )
        return build_user_config_payload(str(request.base_url))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


async def get_audio_or_empty(text, voice_speed=None, voice_id=None):
    if not text:
        return ""
    try:
        return await asyncio.wait_for(
            synthesize_speech(text, voice_speed=voice_speed, voice_id=voice_id),
            timeout=TTS_SENTENCE_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        preview = text.strip().replace("\n", " ")[:40]
        print(f"TTS生成超时，使用静音回退: {preview}")
        set_last_tts_error("语音播报请求超时。")
        record_runtime_warning(
            "tts.timeout",
            "单句 TTS 超时，已回退为静音片段",
            text_preview=preview,
        )
        return ""
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"TTS生成失败，使用静音回退: {exc}")
        set_last_tts_error(str(exc))
        record_runtime_warning(
            "tts.failed",
            "单句 TTS 合成失败，已回退为静音片段",
            error=str(exc),
        )
        return ""


def lookup_knowledge_context(prompt: str, filters: dict | None = None):
    kb = get_kb()
    chunks = kb.search(prompt, top_k=3, filters=filters)
    return {
        "chunks": chunks,
        "context": format_knowledge_context(chunks),
        "sources": summarize_sources(chunks),
    }


def print_runtime_check(args) -> None:
    apply_saved_user_config_to_environment(force_reload=True)
    initialize_runtime_state()
    runtime = build_runtime_status(args=args, include_kb=False, use_live_runtime=False)
    record_runtime_event(
        "runtime.check",
        "已执行运行时检查",
        runtime_mode=runtime["runtime_mode"],
        llm_mode=runtime["llm_mode"],
        asr_mode=runtime["asr_mode"],
        tts_mode=runtime["tts_mode"],
    )
    print(json.dumps(runtime, ensure_ascii=False, indent=2))


def validate_kb_upload(file_name: str, raw_bytes: bytes) -> None:
    safe_name = Path(file_name or "").name
    if not safe_name:
        raise ValueError("请先选择要上传的教材文件。")
    if not raw_bytes:
        raise ValueError("上传文件为空，请重新选择文件。")
    if len(raw_bytes) > MAX_KB_UPLOAD_BYTES:
        size_mb = round(MAX_KB_UPLOAD_BYTES / (1024 * 1024), 1)
        raise ValueError(f"上传文件过大，请控制在 {size_mb} MB 以内。")


def extract_ready_sentences(buffer: str, min_prefix_length: int = 8) -> tuple[list[str], str]:
    ready_sentences = []
    remaining = buffer

    while len(remaining) >= min_prefix_length:
        punctuation_pos = -1
        for index, char in enumerate(remaining[min_prefix_length:]):
            if char in PUNCTUATION_SET:
                punctuation_pos = index + min_prefix_length
                break
        if punctuation_pos == -1:
            break
        ready_sentences.append(remaining[: punctuation_pos + 1])
        remaining = remaining[punctuation_pos + 1 :]

    return ready_sentences, remaining


async def llm_sentence_producer(
    stream,
    sentence_queue: asyncio.Queue,
    *,
    turn_id: str | None = None,
) -> str:
    llm_answer_cache = ""
    full_answer = ""
    was_cancelled = False
    first_chunk_received = False

    try:
        async for chunk in iterate_stream_chunks(stream):
            if not getattr(chunk, "choices", None):
                continue

            delta = getattr(chunk.choices[0], "delta", None)
            content = getattr(delta, "content", None)
            if not content:
                continue

            if not first_chunk_received:
                mark_runtime_llm_first_chunk(turn_id)
                first_chunk_received = True
            llm_answer_cache += content
            full_answer += content
            ready_sentences, llm_answer_cache = extract_ready_sentences(llm_answer_cache)
            for sentence in ready_sentences:
                await sentence_queue.put(sentence)
    except asyncio.CancelledError:
        was_cancelled = True
        raise
    except Exception as exc:
        print(f"LLM流式输出异常，使用友好收尾: {exc}")
        if not full_answer.strip():
            fallback_text = "当前回答中途断开了，我先按演示模式帮你收个尾。"
            full_answer = fallback_text
            await sentence_queue.put(fallback_text)
    finally:
        if not was_cancelled:
            if llm_answer_cache.strip():
                await sentence_queue.put(llm_answer_cache)
            await sentence_queue.put(PIPELINE_END)

    return full_answer.strip() or llm_answer_cache.strip()


async def tts_pipeline_worker(
    sentence_queue: asyncio.Queue,
    payload_queue: asyncio.Queue,
    *,
    voice_speed=None,
    voice_id=None,
    sources: list | None = None,
    turn_id: str | None = None,
) -> None:
    first_audio_sent = False
    try:
        while True:
            sentence = await sentence_queue.get()
            if sentence is PIPELINE_END:
                break
            audio = await get_audio_or_empty(
                sentence,
                voice_id=voice_id,
                voice_speed=voice_speed,
            )
            if audio and not first_audio_sent:
                mark_runtime_tts_first_audio(turn_id)
                first_audio_sent = True
            await payload_queue.put(PipelinePayload(text=sentence, audio=audio, endpoint=False))
    except asyncio.CancelledError:
        raise
    else:
        await payload_queue.put(
            PipelinePayload(text="", audio="", endpoint=True, sources=sources or [])
        )


async def iterate_stream_chunks(stream):
    if hasattr(stream, "__aiter__"):
        async for chunk in stream:
            yield chunk
        return

    loop = asyncio.get_running_loop()
    chunk_queue: asyncio.Queue = asyncio.Queue()

    def pump_sync_stream() -> None:
        try:
            for chunk in stream:
                loop.call_soon_threadsafe(
                    chunk_queue.put_nowait,
                    (SYNC_STREAM_CHUNK, chunk),
                )
        except Exception as exc:
            loop.call_soon_threadsafe(
                chunk_queue.put_nowait,
                (SYNC_STREAM_ERROR, exc),
            )
        finally:
            loop.call_soon_threadsafe(
                chunk_queue.put_nowait,
                (SYNC_STREAM_DONE, STREAM_END),
            )

    worker = threading.Thread(target=pump_sync_stream, daemon=True)
    worker.start()

    while True:
        event_type, payload = await chunk_queue.get()
        if event_type == SYNC_STREAM_CHUNK:
            yield payload
            continue
        if event_type == SYNC_STREAM_ERROR:
            raise payload
        break


async def gen_stream(
    prompt,
    session_id=None,
    persona="default",
    teaching_mode=False,
    use_knowledge=False,
    knowledge_filters=None,
    asr=False,
    voice_speed=None,
    voice_id=None,
):
    if asr:
        yield f"{json.dumps({'prompt': prompt}, ensure_ascii=False)}\n"

    knowledge_context = ""
    sources = []
    if use_knowledge:
        knowledge = lookup_knowledge_context(prompt, filters=knowledge_filters)
        knowledge_context = knowledge["context"]
        sources = knowledge["sources"]

    print("----- streaming request -----")
    stream, session = llm_stream(
        prompt,
        session_id=session_id,
        persona=persona,
        teaching_mode=teaching_mode,
        knowledge_context=knowledge_context,
    )
    turn_id = begin_runtime_turn(
        session_id=session.session_id,
        persona=session.persona,
        input_mode="asr" if asr else "text",
    )
    sentence_queue: asyncio.Queue = asyncio.Queue(maxsize=PIPELINE_SENTENCE_QUEUE_MAXSIZE)
    payload_queue: asyncio.Queue = asyncio.Queue(maxsize=PIPELINE_PAYLOAD_QUEUE_MAXSIZE)
    producer_task = asyncio.create_task(
        llm_sentence_producer(stream, sentence_queue, turn_id=turn_id)
    )
    worker_task = asyncio.create_task(
        tts_pipeline_worker(
            sentence_queue,
            payload_queue,
            voice_speed=voice_speed,
            voice_id=voice_id,
            sources=sources,
            turn_id=turn_id,
        )
    )
    full_answer = ""
    turn_status = "cancelled"

    try:
        while True:
            payload: PipelinePayload = await payload_queue.get()
            yield f"{json.dumps(payload.to_dict(session.session_id), ensure_ascii=False)}\n"
            if payload.endpoint:
                turn_status = "completed"
                break
            await asyncio.sleep(0.02)
    finally:
        full_answer = await finalize_pipeline_tasks(
            producer_task=producer_task,
            worker_task=worker_task,
            sentence_queue=sentence_queue,
        )
        end_runtime_turn(turn_id, status=turn_status)

    if full_answer:
        session.add_message("assistant", full_answer, sources=sources)


async def finalize_pipeline_tasks(
    *,
    producer_task: asyncio.Task,
    worker_task: asyncio.Task,
    sentence_queue: asyncio.Queue,
) -> str:
    if not producer_task.done():
        producer_task.cancel()
    try:
        sentence_queue.put_nowait(PIPELINE_END)
    except asyncio.QueueFull:
        pass
    except RuntimeError:
        pass
    if not worker_task.done():
        worker_task.cancel()

    producer_result, worker_result = await asyncio.gather(
        producer_task,
        worker_task,
        return_exceptions=True,
    )

    if isinstance(worker_result, Exception) and not isinstance(worker_result, asyncio.CancelledError):
        print(f"TTS流水线提前结束: {worker_result}")

    if isinstance(producer_result, str):
        return producer_result
    if isinstance(producer_result, Exception) and not isinstance(
        producer_result,
        asyncio.CancelledError,
    ):
        print(f"LLM流水线提前结束: {producer_result}")
    return ""


@app.get("/healthz")
async def healthz():
    return build_health_status()


@app.get("/runtime/status")
async def runtime_status():
    return build_runtime_status()


@app.websocket("/asr")
async def websocket_asr(websocket: WebSocket, samplerate: int = 16000):
    await websocket.accept()

    speech_runtime = get_speech_runtime_status()
    if not speech_runtime["asr_ready"]:
        record_runtime_warning(
            "asr.unavailable",
            "ASR 当前不可用，已提示前端切换文字模式",
            reason=speech_runtime["asr_reason"],
        )
        await websocket.send_json(
            {
                "text": f"语音识别当前不可用，请先使用文字模式。{speech_runtime['asr_reason']}",
                "finished": True,
                "idx": -1,
            }
        )
        await websocket.close()
        return

    asr_stream = await start_managed_asr_stream(samplerate)
    if not asr_stream:
        await websocket.close()
        return

    async def task_recv_pcm():
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            if "text" in data.keys():
                text_data = data["text"]
                if text_data.strip() == "vad":
                    await asr_stream.vad_touched()
            elif "bytes" in data.keys():
                pcm_bytes = data["bytes"]
                if not pcm_bytes:
                    return
                await asr_stream.write(pcm_bytes)

    async def task_send_result():
        while True:
            result: ASRResult = await asr_stream.read()
            if not result:
                return
            await websocket.send_json(result.to_dict())

    try:
        await asyncio.gather(task_recv_pcm(), task_send_result())
    except WebSocketDisconnect:
        print("asr: disconnected")
        record_runtime_event("asr.disconnected", "语音识别 websocket 已断开")
    finally:
        await asr_stream.close()


@app.post("/session/new")
async def create_demo_session(request: Request):
    body = await read_json_object(request, strict=False)

    persona = body.get("persona", "default")
    session = create_session(persona=persona)
    record_runtime_event(
        "session.created",
        "已创建新会话",
        session_id=session.session_id,
        persona=session.persona,
        title=session.title,
    )
    return {
        "session_id": session.session_id,
        "title": session.title,
        "persona": session.persona,
        "persona_name": TEACHING_PERSONAS[session.persona]["label"],
    }


@app.get("/session/list")
async def list_demo_sessions(limit: int = 20):
    return list_sessions(limit=limit)


@app.get("/session/{session_id}")
async def get_demo_session(session_id: str):
    detail = get_session_detail(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return detail


@app.post("/session/{session_id}/reset")
async def reset_demo_session(session_id: str):
    session = reset_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": session.session_id,
        "title": session.title,
        "persona": session.persona,
        "status": "reset",
    }


@app.delete("/session/{session_id}")
async def delete_demo_session(session_id: str):
    if not delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session_id": session_id, "status": "deleted"}


@app.post("/kb/upload")
async def kb_upload(
    file: UploadFile = File(...),
    tag: str = Form(""),
    subject: str = Form(""),
    grade: str = Form(""),
    chapter: str = Form(""),
):
    try:
        content = await file.read(MAX_KB_UPLOAD_BYTES + 1)
        validate_kb_upload(file.filename or "", content)
        record = get_kb().add_uploaded_file(
            file_name=file.filename or "",
            raw_bytes=content,
            metadata={
                "tag": tag,
                "subject": subject,
                "grade": grade,
                "chapter": chapter,
            },
        )
        record_runtime_event(
            "knowledge.uploaded",
            "教材已上传并完成索引",
            doc_id=record["doc_id"],
            file_name=record["file_name"],
            characters=record["characters"],
        )
        return record
    except ValueError as exc:
        record_runtime_warning(
            "knowledge.upload_validation_failed",
            "教材上传校验失败",
            file_name=file.filename or "",
            error=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        record_runtime_error(
            "knowledge.upload_failed",
            "教材上传或解析失败",
            file_name=file.filename or "",
            error=str(exc),
        )
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/kb/list")
async def kb_list():
    return get_kb().list_documents()


@app.delete("/kb/{doc_id}")
async def kb_delete(doc_id: str):
    try:
        get_kb().remove_document(doc_id)
        record_runtime_event("knowledge.deleted", "教材已删除", doc_id=doc_id)
        return {"status": "deleted", "doc_id": doc_id}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/kb/search")
async def kb_search(
    query: str,
    top_k: int = 3,
    tag: str = "",
    subject: str = "",
    grade: str = "",
    chapter: str = "",
):
    filters = {
        "tag": tag,
        "subject": subject,
        "grade": grade,
        "chapter": chapter,
    }
    results = get_kb().search(query=query, top_k=top_k, filters=filters)
    return [
        {
            "doc_id": chunk.doc_id,
            "content": chunk.content,
            "source": chunk.metadata.get("source", ""),
            "tag": chunk.metadata.get("tag", ""),
            "score": round(chunk.score, 4),
        }
        for chunk in results
    ]


@app.post("/eb_stream")
async def eb_stream(request: Request):
    try:
        body = await read_json_object(request, strict=True)
        params = parse_stream_request_body(body)
        return StreamingResponse(
            gen_stream(
                params["prompt"],
                session_id=params["session_id"],
                persona=params["persona"],
                teaching_mode=params["teaching_mode"],
                use_knowledge=params["use_knowledge"],
                knowledge_filters=params["knowledge_filters"],
                asr=False,
                voice_speed=params["voice_speed"],
                voice_id=params["voice_id"],
            ),
            media_type="application/json",
        )
    except ValueError as exc:
        record_runtime_warning(
            "stream.request_validation_failed",
            "流式问答请求校验失败",
            error=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        record_runtime_error(
            "stream.request_failed",
            "流式问答请求失败",
            error=str(exc),
        )
        raise HTTPException(status_code=500, detail=str(exc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8888, help="port number")
    parser.add_argument("--addr", type=str, default="0.0.0.0", help="serve address")
    parser.add_argument(
        "--asr-provider", type=str, default="cpu", help="onnx provider, cpu or cuda"
    )
    parser.add_argument(
        "--tts-provider", type=str, default="cpu", help="onnx provider, cpu or cuda"
    )
    parser.add_argument("--threads", type=int, default=2, help="number of threads")
    parser.add_argument(
        "--models-root", type=str, default=discover_models_root(), help="model root directory"
    )
    parser.add_argument(
        "--asr-model",
        type=str,
        default="zipformer-bilingual",
        help="ASR model name: zipformer-bilingual, sensevoice, paraformer-trilingual, paraformer-en, whisper-medium",
    )
    parser.add_argument(
        "--asr-lang",
        type=str,
        default="zh",
        help="ASR language, zh, en, ja, ko, yue",
    )
    parser.add_argument(
        "--tts-model",
        type=str,
        default="sherpa-onnx-vits-zh-ll",
        help="TTS model name: vits-zh-hf-theresa, vits-melo-tts-zh_en",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="inspect runtime configuration without starting the web service",
    )

    args = parser.parse_args()

    if args.tts_model == "vits-melo-tts-zh_en" and args.tts_provider == "cuda":
        print("vits-melo-tts-zh_en does not support CUDA fallback to CPU")
        args.tts_provider = "cpu"

    if args.check:
        print_runtime_check(args)
        raise SystemExit(0)

    uvicorn.run(app, host=args.addr, port=args.port)
