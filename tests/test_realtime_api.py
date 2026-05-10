import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable
from unittest.mock import patch

from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_DEMO_ROOT = PROJECT_ROOT / "web_demo"
if str(WEB_DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO_ROOT))

import server_realtime
from voiceapi import knowledge_base as knowledge_base_module
from voiceapi import llm as llm_module
from voiceapi.runtime_state import shutdown_runtime_state


def parse_stream_lines(raw_text: str) -> list[dict]:
    return [
        json.loads(line)
        for line in raw_text.splitlines()
        if line.strip()
    ]


def collect_assistant_text(events: Iterable[dict]) -> str:
    return "".join(event.get("text", "") for event in events)


class RealtimeApiTests(unittest.TestCase):
    @staticmethod
    def reset_runtime_singletons():
        previous_kb = knowledge_base_module._kb_instance
        knowledge_base_module._kb_instance = None
        llm_module._registry = None
        llm_module._registry_signature = None
        shutdown_runtime_state()
        return previous_kb

    @contextmanager
    def make_client(self, *, temp_dir=None):
        owns_temp_dir = temp_dir is None
        temp_dir_cm = tempfile.TemporaryDirectory() if owns_temp_dir else None
        base_dir = temp_dir_cm.name if temp_dir_cm is not None else temp_dir
        try:
            db_path = str(Path(base_dir) / "demo.sqlite3")
            log_dir = str(Path(base_dir) / "runtime_logs")
            env = {
                "DEMO_LLM_MODE": "mock",
                "ASR_BACKEND": "disabled",
                "TTS_BACKEND": "disabled",
                "KB_PERSIST_DIR": str(base_dir),
                "DB_PATH": db_path,
                "RUNTIME_LOG_DIR": log_dir,
                "USER_CONFIG_PATH": str(Path(base_dir) / "user_settings.json"),
            }
            previous_kb = self.reset_runtime_singletons()
            with patch.dict(os.environ, env, clear=False):
                with TestClient(server_realtime.app) as client:
                    yield client
            knowledge_base_module._kb_instance = previous_kb
            shutdown_runtime_state()
        finally:
            if temp_dir_cm is not None:
                temp_dir_cm.cleanup()

    def test_runtime_and_health_endpoints_expose_realtime_fields(self):
        with self.make_client() as client:
            runtime = client.get("/runtime/status")
            self.assertEqual(runtime.status_code, 200)
            runtime_payload = runtime.json()
            self.assertIn("llm_source", runtime_payload)
            self.assertIn("streaming_strategy", runtime_payload)
            self.assertEqual(runtime_payload["streaming_strategy"], "pipeline")
            self.assertEqual(runtime_payload["session_persistence"], "sqlite")
            self.assertTrue(runtime_payload["persistence_ready"])
            self.assertTrue(runtime_payload["db_path"].endswith("demo.sqlite3"))
            self.assertIn("log_path", runtime_payload)

            health = client.get("/healthz")
            self.assertEqual(health.status_code, 200)
            health_payload = health.json()
            self.assertIn(health_payload["status"], {"ok", "degraded"})
            self.assertIn("blocking_issues", health_payload)

    def test_user_config_roundtrip_updates_frontend_runtime_config(self):
        with self.make_client() as client:
            save_response = client.post(
                "/user/config",
                json={
                    "demo_llm_mode": "provider",
                    "chat_provider": "zhipu",
                    "chat_api_key": "demo-key",
                    "chat_base_url": "https://open.bigmodel.cn/api/paas/v4/",
                    "chat_model": "glm-5",
                    "zhipu_tts_api_key": "tts-key",
                    "zhipu_tts_model": "glm-tts",
                    "public_base_url": "http://127.0.0.1:9999",
                    "dialog_api_url": "",
                    "asr_ws_url": "",
                },
            )
            self.assertEqual(save_response.status_code, 200)
            saved_payload = save_response.json()
            self.assertEqual(saved_payload["chat_provider"], "zhipu")
            self.assertEqual(saved_payload["chat_model"], "glm-5")
            self.assertEqual(saved_payload["public_base_url"], "http://127.0.0.1:9999")
            self.assertTrue(saved_payload["chat_api_key_configured"])
            self.assertTrue(saved_payload["zhipu_tts_api_key_configured"])
            self.assertEqual(
                saved_payload["dialog_api_url_effective"],
                "http://127.0.0.1:9999/eb_stream",
            )

            config_response = client.get("/user/config")
            self.assertEqual(config_response.status_code, 200)
            config_payload = config_response.json()
            self.assertEqual(config_payload["chat_provider"], "zhipu")
            self.assertEqual(config_payload["chat_model"], "glm-5")
            self.assertEqual(Path(config_payload["config_path"]).name, "user_settings.json")

            frontend_response = client.get("/frontend/config")
            self.assertEqual(frontend_response.status_code, 200)
            frontend_payload = frontend_response.json()
            self.assertEqual(frontend_payload["public_base_url"], "http://127.0.0.1:9999")
            self.assertEqual(frontend_payload["dialog_api_url"], "http://127.0.0.1:9999/eb_stream")
            self.assertEqual(frontend_payload["asr_ws_url"], "ws://127.0.0.1:9999/asr?samplerate=16000")

    def test_user_config_preserves_generic_chat_configuration(self):
        with self.make_client() as client:
            save_response = client.post(
                "/user/config",
                json={
                    "demo_llm_mode": "provider",
                    "chat_provider": "generic",
                    "chat_api_key": "generic-key",
                    "chat_base_url": "https://generic.example/v1",
                    "chat_model": "gpt-5.3-codex-spark",
                },
            )
            self.assertEqual(save_response.status_code, 200)
            saved_payload = save_response.json()
            self.assertEqual(saved_payload["chat_provider"], "generic")
            self.assertEqual(saved_payload["chat_base_url"], "https://generic.example/v1")
            self.assertEqual(saved_payload["chat_model"], "gpt-5.3-codex-spark")
            self.assertTrue(saved_payload["chat_api_key_configured"])

            config_response = client.get("/user/config")
            self.assertEqual(config_response.status_code, 200)
            config_payload = config_response.json()
            self.assertEqual(config_payload["chat_provider"], "generic")
            self.assertEqual(config_payload["chat_base_url"], "https://generic.example/v1")
            self.assertEqual(config_payload["chat_model"], "gpt-5.3-codex-spark")

    def test_user_config_endpoint_reflects_environment_without_exposing_keys(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = str(Path(temp_dir) / "demo.sqlite3")
            log_dir = str(Path(temp_dir) / "runtime_logs")
            env = {
                "DEMO_LLM_MODE": "provider",
                "ASR_BACKEND": "disabled",
                "TTS_BACKEND": "disabled",
                "KB_PERSIST_DIR": str(temp_dir),
                "DB_PATH": db_path,
                "RUNTIME_LOG_DIR": log_dir,
                "USER_CONFIG_PATH": str(Path(temp_dir) / "user_settings.json"),
                "LLM_PROVIDER": "generic",
                "LLM_API_KEY": "generic-key",
                "LLM_BASE_URL": "https://generic.example/v1",
                "LLM_MODEL": "gpt-5.3-codex-spark",
            }
            previous_kb = self.reset_runtime_singletons()
            try:
                with patch.dict(os.environ, env, clear=False):
                    with TestClient(server_realtime.app) as client:
                        response = client.get("/user/config")
                        self.assertEqual(response.status_code, 200)
                        payload = response.json()
                        self.assertEqual(payload["chat_provider"], "generic")
                        self.assertEqual(payload["chat_base_url"], "https://generic.example/v1")
                        self.assertEqual(payload["chat_model"], "gpt-5.3-codex-spark")
                        self.assertTrue(payload["chat_api_key_configured"])
                        self.assertEqual(payload["chat_api_key"], "")
            finally:
                knowledge_base_module._kb_instance = previous_kb
                shutdown_runtime_state()

    def test_session_memory_and_reset_roundtrip(self):
        with self.make_client() as client:
            session_response = client.post("/session/new", json={"persona": "math"})
            self.assertEqual(session_response.status_code, 200)
            session_id = session_response.json()["session_id"]

            first_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "请解释勾股定理。",
                    "session_id": session_id,
                    "persona": "math",
                },
            )
            self.assertEqual(first_response.status_code, 200)
            first_events = parse_stream_lines(first_response.text)
            self.assertTrue(first_events)
            self.assertTrue(first_events[-1]["endpoint"])

            memory_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "我刚才问了什么？",
                    "session_id": session_id,
                    "persona": "math",
                },
            )
            self.assertEqual(memory_response.status_code, 200)
            memory_text = collect_assistant_text(parse_stream_lines(memory_response.text))
            self.assertIn("勾股定理", memory_text)

            reset_response = client.post(f"/session/{session_id}/reset")
            self.assertEqual(reset_response.status_code, 200)

            forgotten_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "我刚才问了什么？",
                    "session_id": session_id,
                    "persona": "math",
                },
            )
            self.assertEqual(forgotten_response.status_code, 200)
            forgotten_text = collect_assistant_text(parse_stream_lines(forgotten_response.text))
            self.assertIn("还没有上一题", forgotten_text)

    def test_session_list_detail_delete_and_restore_across_restart(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            created_session_id = None
            with self.make_client(temp_dir=temp_dir) as client:
                session_response = client.post("/session/new", json={"persona": "english"})
                self.assertEqual(session_response.status_code, 200)
                created_payload = session_response.json()
                created_session_id = created_payload["session_id"]

                first_response = client.post(
                    "/eb_stream",
                    json={
                        "input_mode": "text",
                        "prompt": "请讲一下 photosynthesis 是什么。",
                        "session_id": created_session_id,
                        "persona": "english",
                    },
                )
                self.assertEqual(first_response.status_code, 200)

            with self.make_client(temp_dir=temp_dir) as client:
                list_response = client.get("/session/list")
                self.assertEqual(list_response.status_code, 200)
                sessions = list_response.json()
                self.assertTrue(any(item["session_id"] == created_session_id for item in sessions))

                detail_response = client.get(f"/session/{created_session_id}")
                self.assertEqual(detail_response.status_code, 200)
                detail = detail_response.json()
                self.assertEqual(detail["persona"], "english")
                self.assertEqual(detail["message_count"], 2)
                self.assertIn("photosynthesis", detail["title"])

                delete_response = client.delete(f"/session/{created_session_id}")
                self.assertEqual(delete_response.status_code, 200)

                missing_response = client.get(f"/session/{created_session_id}")
                self.assertEqual(missing_response.status_code, 404)

    def test_knowledge_base_upload_search_and_delete_roundtrip(self):
        with self.make_client() as client:
            upload_response = client.post(
                "/kb/upload",
                files={"file": ("math.txt", "勾股定理适用于直角三角形。".encode("utf-8"), "text/plain")},
                data={"tag": "几何", "subject": "math"},
            )
            self.assertEqual(upload_response.status_code, 200)
            record = upload_response.json()
            self.assertEqual(record["file_name"], "math.txt")

            list_response = client.get("/kb/list")
            self.assertEqual(list_response.status_code, 200)
            listed = list_response.json()
            self.assertEqual(len(listed), 1)

            search_response = client.get("/kb/search", params={"query": "勾股定理", "top_k": 3})
            self.assertEqual(search_response.status_code, 200)
            results = search_response.json()
            self.assertTrue(results)
            self.assertEqual(results[0]["doc_id"], record["doc_id"])

            delete_response = client.delete(f"/kb/{record['doc_id']}")
            self.assertEqual(delete_response.status_code, 200)

            final_list = client.get("/kb/list")
            self.assertEqual(final_list.status_code, 200)
            self.assertEqual(final_list.json(), [])

    def test_stream_request_validation_returns_user_friendly_400s(self):
        with self.make_client() as client:
            missing_prompt = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "   ",
                },
            )
            self.assertEqual(missing_prompt.status_code, 400)
            self.assertIn("prompt", missing_prompt.json()["detail"])

            invalid_mode = client.post(
                "/eb_stream",
                json={
                    "input_mode": "voice",
                    "prompt": "你好",
                },
            )
            self.assertEqual(invalid_mode.status_code, 400)
            self.assertIn("仅支持", invalid_mode.json()["detail"])

            invalid_voice_speed = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "你好",
                    "voice_speed": "fast",
                },
            )
            self.assertEqual(invalid_voice_speed.status_code, 400)
            self.assertIn("voice_speed", invalid_voice_speed.json()["detail"])

            invalid_json = client.post(
                "/eb_stream",
                data="not-json",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(invalid_json.status_code, 400)
            self.assertIn("JSON", invalid_json.json()["detail"])


if __name__ == "__main__":
    unittest.main()
