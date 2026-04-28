import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_DEMO_ROOT = PROJECT_ROOT / "web_demo"
if str(WEB_DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO_ROOT))

from voiceapi.knowledge_base import DocumentLoader, KnowledgeBase


class KnowledgeBaseTests(unittest.TestCase):
    def test_incremental_add_and_remove_do_not_reload_existing_docs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kb = KnowledgeBase(persist_dir=temp_dir)

            with patch.object(kb.loader, "load", wraps=kb.loader.load) as load_spy:
                first = kb.add_uploaded_file("math.txt", "勾股定理用于直角三角形。".encode("utf-8"))
                self.assertEqual(load_spy.call_count, 1)

                second = kb.add_uploaded_file("code.txt", "Python while 循环适合重复执行。".encode("utf-8"))
                self.assertEqual(load_spy.call_count, 2)

                kb.remove_document(first["doc_id"])
                self.assertEqual(load_spy.call_count, 2)

            results = kb.search("Python while", top_k=3)
            self.assertTrue(results)
            self.assertEqual(results[0].doc_id, second["doc_id"])

    def test_empty_document_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kb = KnowledgeBase(persist_dir=temp_dir)
            with self.assertRaisesRegex(ValueError, "为空"):
                kb.add_uploaded_file("empty.txt", b"")

    def test_restart_reuses_persisted_chunk_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kb = KnowledgeBase(persist_dir=temp_dir)
            record = kb.add_uploaded_file(
                "lesson.txt",
                "牛顿第一定律描述的是惯性。".encode("utf-8"),
            )

            with patch.object(DocumentLoader, "load", wraps=DocumentLoader.load) as load_spy:
                restarted = KnowledgeBase(persist_dir=temp_dir)
                self.assertEqual(load_spy.call_count, 0)

            results = restarted.search("惯性", top_k=3)
            self.assertTrue(results)
            self.assertEqual(results[0].doc_id, record["doc_id"])


if __name__ == "__main__":
    unittest.main()
