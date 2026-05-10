import json
import os
import sys
import time
import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_DEMO_ROOT = PROJECT_ROOT / "web_demo"
if str(WEB_DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO_ROOT))

from server_realtime import (
    MAX_KB_UPLOAD_BYTES,
    get_audio_or_empty,
    iterate_stream_chunks,
    validate_kb_upload,
)
from voiceapi.llm import LLMService, create_session, llm_stream, reset_session
from voiceapi.runtime import build_health_status, build_runtime_status
from voiceapi.runtime_state import shutdown_runtime_state
from voiceapi.session_store import SessionRegistry
from voiceapi.speech import CloudASRStream, SpeechService
from voiceapi.user_config import (
    apply_saved_user_config_to_environment,
    apply_user_config_to_environment,
    build_user_config_payload,
    save_user_config,
)


def collect_stream_text(stream) -> str:
    parts = []
    for chunk in stream:
        if not getattr(chunk, "choices", None):
            continue
        delta = getattr(chunk.choices[0], "delta", None)
        content = getattr(delta, "content", None)
        if content:
            parts.append(content)
    return "".join(parts)


class RealtimeRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base_env = {
            "DEMO_LLM_MODE": "auto",
            "ZHIPU_API_KEY": "",
            "ZHIPU_BASE_URL": "",
            "ZHIPU_MODEL": "",
            "ZHIPU_EMBEDDING_MODEL": "",
            "LLM_API_KEY": "",
            "LLM_BASE_URL": "",
            "LLM_MODEL": "",
            "EMBEDDING_MODEL": "",
            "ASR_BACKEND": "",
            "TTS_BACKEND": "",
            "CLOUD_ASR_URL": "",
            "CLOUD_TTS_URL": "",
            "ZHIPU_TTS_API_KEY": "",
            "ZHIPU_TTS_BASE_URL": "",
            "ZHIPU_TTS_MODEL": "",
            "TTS_API_KEY": "",
            "TTS_BASE_URL": "",
            "TTS_MODEL": "",
        }

    def make_args(self) -> SimpleNamespace:
        return SimpleNamespace(
            models_root=str(PROJECT_ROOT / "tmp_test_models"),
            asr_provider="cpu",
            tts_provider="cpu",
            threads=2,
            asr_model="zipformer-bilingual",
            asr_lang="zh",
            tts_model="sherpa-onnx-vits-zh-ll",
        )

    def test_generic_provider_uses_generic_url_and_model(self):
        env = {
            **self.base_env,
            "LLM_API_KEY": "generic-key",
            "LLM_BASE_URL": "https://generic.example/v1",
            "LLM_MODEL": "generic-model",
            "ZHIPU_BASE_URL": "https://open.bigmodel.cn/api/paas/v4/",
            "ZHIPU_MODEL": "glm-4-flash",
        }
        with patch.dict(os.environ, env, clear=False):
            runtime = LLMService().resolve_runtime()

        self.assertEqual(runtime["source"], "generic")
        self.assertEqual(runtime["base_url"], "https://generic.example/v1")
        self.assertEqual(runtime["model"], "generic-model")

    def test_unified_generic_user_config_maps_back_to_generic_runtime(self):
        env = {
            **self.base_env,
            "ZHIPU_BASE_URL": "https://open.bigmodel.cn/api/paas/v4/",
            "ZHIPU_MODEL": "glm-4-flash",
        }
        with patch.dict(os.environ, env, clear=False):
            apply_user_config_to_environment(
                {
                    "demo_llm_mode": "provider",
                    "chat_provider": "generic",
                    "chat_api_key": "generic-key",
                    "chat_base_url": "https://generic.example/v1",
                    "chat_model": "gpt-5.3-codex-spark",
                }
            )
            runtime = LLMService().resolve_runtime()

        self.assertEqual(runtime["source"], "generic")
        self.assertEqual(runtime["base_url"], "https://generic.example/v1")
        self.assertEqual(runtime["model"], "gpt-5.3-codex-spark")

    def test_partial_user_config_save_preserves_environment_credentials(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env = {
                **self.base_env,
                "USER_CONFIG_PATH": str(Path(temp_dir) / "user_settings.json"),
                "ZHIPU_API_KEY": "env-zhipu-key",
                "TTS_API_KEY": "env-tts-key",
            }
            with patch.dict(os.environ, env, clear=False):
                save_user_config({"public_base_url": "http://127.0.0.1:9999"})
                applied = apply_saved_user_config_to_environment(force_reload=True)

                self.assertEqual(os.environ["ZHIPU_API_KEY"], "env-zhipu-key")
                self.assertEqual(os.environ["TTS_API_KEY"], "env-tts-key")
                self.assertEqual(applied["zhipu_api_key"], "env-zhipu-key")
                self.assertEqual(applied["tts_api_key"], "env-tts-key")

    def test_user_config_payload_reflects_runtime_without_exposing_secrets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env = {
                **self.base_env,
                "USER_CONFIG_PATH": str(Path(temp_dir) / "user_settings.json"),
                "LLM_PROVIDER": "generic",
                "LLM_API_KEY": "generic-key",
                "LLM_BASE_URL": "https://generic.example/v1",
                "LLM_MODEL": "gpt-5.3-codex-spark",
                "ZHIPU_TTS_API_KEY": "tts-key",
            }
            with patch.dict(os.environ, env, clear=False):
                payload = build_user_config_payload("http://127.0.0.1:8888/")

        self.assertEqual(payload["chat_provider"], "generic")
        self.assertEqual(payload["chat_base_url"], "https://generic.example/v1")
        self.assertEqual(payload["chat_model"], "gpt-5.3-codex-spark")
        self.assertTrue(payload["chat_api_key_configured"])
        self.assertEqual(payload["chat_api_key"], "")
        self.assertTrue(payload["zhipu_tts_api_key_configured"])
        self.assertEqual(payload["zhipu_tts_api_key"], "")

    def test_runtime_status_exposes_pipeline_and_hides_local_model_actions_in_cloud_mode(self):
        env = {
            **self.base_env,
            "ASR_BACKEND": "cloud",
            "TTS_BACKEND": "cloud",
            "CLOUD_ASR_URL": "https://example.com/asr",
            "CLOUD_TTS_URL": "https://example.com/tts",
        }
        with patch.dict(os.environ, env, clear=False):
            runtime = build_runtime_status(
                args=self.make_args(),
                include_kb=False,
                use_live_runtime=False,
            )

        self.assertEqual(runtime["streaming_strategy"], "pipeline")
        self.assertEqual(runtime["llm_source"], "none")
        self.assertEqual(runtime["asr_mode"], "cloud")
        self.assertEqual(runtime["tts_mode"], "cloud")
        self.assertFalse(any("ASR 模型" in item for item in runtime["recommended_actions"]))
        self.assertFalse(any("TTS 模型" in item for item in runtime["recommended_actions"]))

    def test_runtime_status_accepts_glm_tts_without_generic_cloud_url(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "cloud",
            "ZHIPU_TTS_API_KEY": "tts-key",
            "ZHIPU_TTS_BASE_URL": "https://open.bigmodel.cn/api/paas/v4/",
            "ZHIPU_TTS_MODEL": "glm-tts",
        }
        with patch.dict(os.environ, env, clear=False):
            runtime = build_runtime_status(
                args=self.make_args(),
                include_kb=False,
                use_live_runtime=False,
            )

        self.assertTrue(runtime["cloud_tts_configured"])
        self.assertEqual(runtime["cloud_tts_provider"], "zhipu")
        self.assertEqual(runtime["tts_mode"], "cloud")
        self.assertTrue(runtime["tts_ready"])
        self.assertFalse(any("TTS 模型" in item for item in runtime["recommended_actions"]))

    def test_runtime_status_accepts_openai_compatible_tts_config(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "cloud",
            "TTS_API_KEY": "tts-key",
            "TTS_BASE_URL": "https://example.com/v1",
            "TTS_MODEL": "glm-tts",
        }
        with patch.dict(os.environ, env, clear=False):
            runtime = build_runtime_status(
                args=self.make_args(),
                include_kb=False,
                use_live_runtime=False,
            )

        self.assertTrue(runtime["cloud_tts_configured"])
        self.assertEqual(runtime["cloud_tts_provider"], "openai_compatible")
        self.assertEqual(runtime["tts_mode"], "cloud")
        self.assertTrue(runtime["tts_ready"])

    def test_runtime_status_marks_tts_unavailable_after_last_error(self):
        speech_runtime = {
            "models_root": str(PROJECT_ROOT / "tmp_test_models"),
            "asr_provider": "cpu",
            "tts_provider": "cpu",
            "asr_backend": "disabled",
            "tts_backend": "cloud",
            "cloud_asr_configured": False,
            "cloud_tts_configured": True,
            "cloud_tts_provider": "openai_compatible",
            "asr_model": "zipformer-bilingual",
            "tts_model": "sherpa-onnx-vits-zh-ll",
            "asr_model_dir": "models/asr",
            "tts_model_dir": "models/tts",
            "asr_model_present": False,
            "tts_model_present": False,
            "asr_missing_files": [],
            "tts_missing_files": [],
            "asr_ready": False,
            "asr_mode": "disabled",
            "asr_reason": "ASR 已显式禁用。",
            "tts_ready": True,
            "tts_mode": "cloud",
            "tts_reason": "当前 TTS 将使用GLM-TTS。",
            "tts_last_error": "HTTP Error 401: Unauthorized",
        }
        llm_runtime = {
            "mode": "mock",
            "source": "none",
            "model": "demo-assistant",
            "embedding_model": "embedding-3",
            "provider_configured": False,
            "embedding_available": False,
            "personas": {"default": "通用助教"},
        }
        session_runtime = {
            "session_persistence": "memory",
            "db_path": "",
            "persistence_ready": True,
            "persistence_error": "",
            "session_count": 1,
        }
        runtime_state = {
            "log_path": "runtime_logs/realtime-runtime.log",
            "latency": {
                "llm_first_chunk_ms": None,
                "tts_first_audio_ms": None,
                "turn_total_ms": None,
                "average_llm_first_chunk_ms": None,
                "average_tts_first_audio_ms": None,
                "average_turn_total_ms": None,
            },
            "last_errors": [],
        }

        with patch("voiceapi.runtime.get_speech_runtime_status", return_value=speech_runtime):
            with patch("voiceapi.runtime.get_llm_runtime_status", return_value=llm_runtime):
                with patch("voiceapi.runtime.get_session_registry_status", return_value=session_runtime):
                    with patch("voiceapi.runtime._build_kb_runtime", return_value={
                        "ready": True,
                        "backend": "tfidf",
                        "reason": "",
                        "documents": 0,
                        "pdf_supported": True,
                    }):
                        with patch("voiceapi.runtime.get_runtime_state_snapshot", return_value=runtime_state):
                            runtime = build_runtime_status()
                            health = build_health_status()

        self.assertFalse(runtime["tts_ready"])
        self.assertEqual(runtime["tts_reason"], "语音播报服务暂未完成配置。")
        self.assertEqual(runtime["runtime_mode"], "文本问答")
        self.assertIn("tts", health["degraded_components"])

    def test_speech_service_prefers_glm_tts_cloud_route(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "cloud",
            "ZHIPU_TTS_API_KEY": "tts-key",
            "ZHIPU_TTS_BASE_URL": "https://open.bigmodel.cn/api/paas/v4/",
            "ZHIPU_TTS_MODEL": "glm-tts",
        }
        service = SpeechService()
        with patch.dict(os.environ, env, clear=False):
            service.initialize(self.make_args())
            with patch("voiceapi.speech._synthesize_with_zhipu_tts", return_value="encoded-audio") as mocked_tts:
                result = asyncio.run(service.synthesize("你好，开始讲解。", voice_id=3, voice_speed=1.1))

        self.assertEqual(result, "encoded-audio")
        mocked_tts.assert_called_once()
        self.assertEqual(service.last_tts_error, "")

    def test_speech_service_records_glm_tts_failure_reason(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "cloud",
            "ZHIPU_TTS_API_KEY": "tts-key",
            "ZHIPU_TTS_BASE_URL": "https://open.bigmodel.cn/api/paas/v4/",
            "ZHIPU_TTS_MODEL": "glm-tts",
        }
        service = SpeechService()
        with patch.dict(os.environ, env, clear=False):
            service.initialize(self.make_args())
            with patch("voiceapi.speech._synthesize_with_zhipu_tts", side_effect=ValueError("bad token")):
                result = asyncio.run(service.synthesize("你好，开始讲解。"))

        self.assertEqual(result, "")
        self.assertEqual(service.last_tts_error, "bad token")

    def test_speech_service_falls_back_to_cloud_when_local_tts_fails(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "auto",
            "CLOUD_TTS_URL": "https://example.com/tts",
        }
        service = SpeechService()
        with patch.dict(os.environ, env, clear=False):
            service.initialize(self.make_args())
            service.tts_status = {"ready": True, "mode": "local", "reason": ""}
            service.tts_cloud_route = {
                "configured": True,
                "provider": "generic",
                "label": "通用云 TTS",
                "endpoint": "https://example.com/tts",
            }
            with patch("voiceapi.speech.get_local_audio", side_effect=RuntimeError("local tts down")):
                with patch.object(service, "_synthesize_with_cloud_route", return_value="cloud-audio") as mocked_cloud:
                    result = asyncio.run(service.synthesize("你好，开始讲解。"))

        self.assertEqual(result, "cloud-audio")
        mocked_cloud.assert_called_once()
        self.assertEqual(service.last_tts_error, "")

    def test_speech_service_uses_openai_compatible_glm_tts_route(self):
        env = {
            **self.base_env,
            "TTS_BACKEND": "cloud",
            "TTS_API_KEY": "tts-key",
            "TTS_BASE_URL": "https://example.com/v1",
            "TTS_MODEL": "glm-tts",
        }
        service = SpeechService()
        with patch.dict(os.environ, env, clear=False):
            service.initialize(self.make_args())
            with patch("voiceapi.speech._synthesize_with_zhipu_tts", return_value="encoded-audio") as mocked_tts:
                result = asyncio.run(service.synthesize("你好，开始讲解。", voice_id=1))

        self.assertEqual(result, "encoded-audio")
        mocked_tts.assert_called_once()

    def test_cloud_asr_stream_processes_vad_in_background(self):
        stream = CloudASRStream(
            endpoint="https://example.com/asr",
            sample_rate=16000,
            language="zh",
        )

        async def scenario():
            await stream.start()
            await stream.write(b"\x01\x00" * 32)
            with patch("voiceapi.speech._post_json", return_value={"text": "测试识别"}):
                await stream.vad_touched()
                first = await asyncio.wait_for(stream.read(), timeout=0.2)
                second = await asyncio.wait_for(stream.read(), timeout=0.2)
            await stream.close()
            return first, second

        first, second = asyncio.run(scenario())
        self.assertEqual(first.text, "测试识别")
        self.assertTrue(first.finished)
        self.assertEqual(first.idx, 0)
        self.assertEqual(second.idx, -1)

    def test_cloud_asr_stream_close_suppresses_late_results(self):
        stream = CloudASRStream(
            endpoint="https://example.com/asr",
            sample_rate=16000,
            language="zh",
        )

        async def scenario():
            gate = threading.Event()

            def delayed_post(*args, **kwargs):
                gate.wait(timeout=1.0)
                return {"text": "迟到结果"}

            await stream.start()
            await stream.write(b"\x01\x00" * 32)
            with patch("voiceapi.speech._post_json", side_effect=delayed_post):
                await stream.vad_touched()
                await asyncio.sleep(0.02)
                await stream.close()
                gate.set()
                result = await asyncio.wait_for(stream.read(), timeout=0.2)
            return result

        result = asyncio.run(scenario())
        self.assertIsNone(result)

    def test_session_reset_forgets_previous_question(self):
        env = {**self.base_env, "DEMO_LLM_MODE": "mock"}
        with patch.dict(os.environ, env, clear=False):
            session = create_session(persona="default")
            first_stream, _ = llm_stream("请解释勾股定理。", session_id=session.session_id)
            collect_stream_text(first_stream)

            memory_stream, _ = llm_stream("我刚才问了什么？", session_id=session.session_id)
            remembered = collect_stream_text(memory_stream)
            self.assertIn("勾股定理", remembered)

            reset_session(session.session_id)
            forgotten_stream, _ = llm_stream("我刚才问了什么？", session_id=session.session_id)
            forgotten = collect_stream_text(forgotten_stream)
            self.assertIn("还没有上一题", forgotten)

    def test_session_registry_prunes_to_max_sessions(self):
        registry = SessionRegistry(max_sessions=2, session_ttl_seconds=3600)
        first = registry.create_session()
        second = registry.create_session()
        now = time.time()
        first.updated_at = now - 10
        second.updated_at = now - 5
        registry.create_session()
        self.assertEqual(len(registry.list_sessions()), 2)

    def test_session_registry_persists_to_sqlite_and_restores(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = str(Path(temp_dir) / "sessions.sqlite3")
            first_registry = SessionRegistry(db_path=db_path)
            session = first_registry.create_session(persona="coding")
            session.add_message("user", "请解释 Python 里的生成器。")
            session.add_message("assistant", "生成器适合按需逐步产出数据。", sources=[])

            second_registry = SessionRegistry(db_path=db_path)
            summaries = second_registry.list_sessions()
            self.assertEqual(len(summaries), 1)
            self.assertEqual(summaries[0]["session_id"], session.session_id)
            self.assertEqual(summaries[0]["persona"], "coding")

            detail = second_registry.get_session_detail(session.session_id)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["title"], "请解释 Python 里的生成器。")
            self.assertEqual(detail["message_count"], 2)
            self.assertEqual(detail["messages"][0]["role"], "user")
            self.assertEqual(detail["messages"][1]["role"], "assistant")
        shutdown_runtime_state()

    def test_upload_validation_rejects_empty_and_oversized_files(self):
        with self.assertRaisesRegex(ValueError, "为空"):
            validate_kb_upload("demo.txt", b"")

        with self.assertRaisesRegex(ValueError, "过大"):
            validate_kb_upload("demo.txt", b"x" * (MAX_KB_UPLOAD_BYTES + 1))

    def test_iterate_stream_chunks_supports_sync_iterables(self):
        stream = [
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="第一句。"))]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="第二句。"))]),
        ]

        async def collect():
            parts = []
            async for chunk in iterate_stream_chunks(stream):
                parts.append(chunk.choices[0].delta.content)
            return parts

        parts = asyncio.run(collect())
        self.assertEqual(parts, ["第一句。", "第二句。"])

    def test_tts_timeout_returns_empty_audio(self):
        async def slow_tts(*args, **kwargs):
            await asyncio.sleep(0.05)
            return "audio-data"

        with patch("server_realtime.TTS_SENTENCE_TIMEOUT_SECONDS", 0.01):
            with patch("server_realtime.synthesize_speech", side_effect=slow_tts):
                with patch("server_realtime.set_last_tts_error") as mocked_error:
                    result = asyncio.run(get_audio_or_empty("这是一句会超时的播报。"))

        self.assertEqual(result, "")
        mocked_error.assert_called_once()

    def test_tts_failure_records_last_error(self):
        async def broken_tts(*args, **kwargs):
            raise RuntimeError("tts crashed")

        with patch("server_realtime.synthesize_speech", side_effect=broken_tts):
            with patch("server_realtime.set_last_tts_error") as mocked_error:
                result = asyncio.run(get_audio_or_empty("这是一句会超时的播报。"))

        self.assertEqual(result, "")
        mocked_error.assert_called_once_with("tts crashed")


if __name__ == "__main__":
    unittest.main()
