from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

DEFAULT_ZHIPU_TTS_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEFAULT_ZHIPU_TTS_MODEL = "glm-tts"
DEFAULT_ZHIPU_TTS_VOICE = "tongtong"
DEFAULT_ZHIPU_TTS_VOLUME = 1.0
DEFAULT_ZHIPU_TTS_RESPONSE_FORMAT = "wav"
DEFAULT_ZHIPU_TTS_SAMPLE_RATE = 24000
DEFAULT_ZHIPU_TTS_VOICE_MAP = {
    0: "tongtong",
    1: "xiaochen",
    2: "chuichui",
    3: "jam",
    4: "kazi",
}
DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/135.0.0.0 Safari/537.36"
)


ASR_MODEL_SPECS = {
    "zipformer-bilingual": {
        "dir_name": "sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20",
        "required_groups": [
            ["encoder-epoch-99-avg-1.onnx"],
            ["decoder-epoch-99-avg-1.onnx"],
            ["joiner-epoch-99-avg-1.onnx"],
            ["tokens.txt"],
        ],
    },
    "sensevoice": {
        "dir_name": "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        "required_groups": [
            ["model.onnx"],
            ["tokens.txt"],
        ],
        "extra_groups": [
            ["silero_vad/silero_vad.onnx"],
        ],
    },
    "paraformer-trilingual": {
        "dir_name": "sherpa-onnx-paraformer-trilingual-zh-cantonese-en",
        "required_groups": [
            ["model.onnx"],
            ["tokens.txt"],
        ],
        "extra_groups": [
            ["silero_vad/silero_vad.onnx"],
        ],
    },
    "paraformer-en": {
        "dir_name": "sherpa-onnx-paraformer-en",
        "required_groups": [
            ["model.onnx"],
            ["tokens.txt"],
        ],
        "extra_groups": [
            ["silero_vad/silero_vad.onnx"],
        ],
    },
}

TTS_MODEL_SPECS = {
    "sherpa-onnx-vits-zh-ll": {
        "dir_name": "sherpa-onnx-vits-zh-ll",
        "required_groups": [
            ["model.onnx"],
            ["lexicon.txt"],
            ["tokens.txt"],
            ["dict"],
        ],
    },
    "vits-zh-hf-theresa": {
        "dir_name": "vits-zh-hf-theresa",
        "required_groups": [
            ["theresa.onnx"],
            ["lexicon.txt"],
            ["tokens.txt"],
            ["dict"],
        ],
    },
    "vits-melo-tts-zh_en": {
        "dir_name": "vits-melo-tts-zh_en",
        "required_groups": [
            ["model.onnx"],
            ["lexicon.txt"],
            ["tokens.txt"],
            ["dict"],
            ["phone.fst"],
            ["date.fst"],
            ["number.fst"],
        ],
    },
}


def _resolve_backend_and_provider(
    primary_key: str,
    legacy_key: str,
    default_backend: str,
    args,
    provider_attr: str,
) -> str:
    backend_value = os.getenv(primary_key, "").strip().lower()
    legacy_value = os.getenv(legacy_key, "").strip().lower()
    provider_value = str(getattr(args, provider_attr, "cpu")).strip().lower() or "cpu"

    if backend_value in {"cpu", "cuda"}:
        provider_value = backend_value
        backend_value = "local"

    if legacy_value in {"cpu", "cuda"}:
        provider_value = legacy_value

    setattr(args, provider_attr, provider_value)
    return backend_value or default_backend


def _post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body) if body else {}


def _post_binary_json(url: str, payload: dict, headers: dict[str, str], timeout: int = 30) -> tuple[bytes, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        body = response.read()
        content_type = ""
        try:
            content_type = response.headers.get_content_type() or ""
        except Exception:
            content_type = response.headers.get("Content-Type", "") or ""
    return body, str(content_type)


try:
    from .asr import ASRResult as LocalASRResult
    from .asr import ASREngineManager, start_asr_stream as start_local_asr_stream
except Exception as exc:
    LocalASRResult = None
    ASREngineManager = None
    start_local_asr_stream = None
    LOCAL_ASR_IMPORT_ERROR = exc
else:
    LOCAL_ASR_IMPORT_ERROR = None

try:
    from .tts import TTSEngineManager, get_audio as get_local_audio
except Exception as exc:
    TTSEngineManager = None
    get_local_audio = None
    LOCAL_TTS_IMPORT_ERROR = exc
else:
    LOCAL_TTS_IMPORT_ERROR = None


def _format_missing_groups(relative_groups: list[list[str]]) -> list[str]:
    formatted = []
    for group in relative_groups:
        formatted.append(" 或 ".join(group))
    return formatted


def _inspect_path_groups(models_root: Path, dir_name: str, path_groups: list[list[str]]) -> dict:
    expected_dir = models_root / dir_name
    missing_groups = []
    for group in path_groups:
        candidates = [models_root / relative_path for relative_path in group]
        if not any(candidate.exists() for candidate in candidates):
            missing_groups.append(group)
    return {
        "model_dir": str(expected_dir),
        "model_present": expected_dir.is_dir() and not missing_groups,
        "missing_files": _format_missing_groups(missing_groups),
    }


def _get_asr_model_spec(args) -> tuple[str, list[list[str]], bool]:
    model_name = getattr(args, "asr_model", "zipformer-bilingual")
    if model_name.startswith("whisper-"):
        dir_name = f"sherpa-onnx-{model_name}"
        base_model_name = model_name.replace("whisper-", "", 1)
        return dir_name, [
            [f"{dir_name}/{base_model_name}-encoder.onnx", f"{dir_name}/{base_model_name}-encoder.int8.onnx"],
            [f"{dir_name}/{base_model_name}-decoder.onnx", f"{dir_name}/{base_model_name}-decoder.int8.onnx"],
            [f"{dir_name}/{base_model_name}-tokens.txt"],
            ["silero_vad/silero_vad.onnx"],
        ], True

    spec = ASR_MODEL_SPECS.get(model_name)
    if spec is None:
        return model_name, [], False

    groups = [[f"{spec['dir_name']}/{entry}" for entry in group] for group in spec["required_groups"]]
    for group in spec.get("extra_groups", []):
        groups.append(group)
    return spec["dir_name"], groups, True


def _get_tts_model_spec(args) -> tuple[str, list[list[str]], bool]:
    model_name = getattr(args, "tts_model", "sherpa-onnx-vits-zh-ll")
    spec = TTS_MODEL_SPECS.get(model_name)
    if spec is None:
        return model_name, [], False
    groups = [[f"{spec['dir_name']}/{entry}" for entry in group] for group in spec["required_groups"]]
    return spec["dir_name"], groups, True


def _inspect_local_asr_model(args, models_root: Path) -> dict:
    dir_name, path_groups, recognized = _get_asr_model_spec(args)
    if not recognized:
        return {
            "model_dir": str(models_root / dir_name),
            "model_present": False,
            "missing_files": [f"未识别的 ASR 模型：{getattr(args, 'asr_model', dir_name)}"],
        }
    return _inspect_path_groups(models_root, dir_name, path_groups)


def _inspect_local_tts_model(args, models_root: Path) -> dict:
    dir_name, path_groups, recognized = _get_tts_model_spec(args)
    if not recognized:
        return {
            "model_dir": str(models_root / dir_name),
            "model_present": False,
            "missing_files": [f"未识别的 TTS 模型：{getattr(args, 'tts_model', dir_name)}"],
        }
    return _inspect_path_groups(models_root, dir_name, path_groups)


def _normalize_base_url(base_url: str, default_base_url: str) -> str:
    normalized = (base_url or "").strip() or default_base_url
    return normalized.rstrip("/") + "/"


def _build_zhipu_tts_endpoint(base_url: str) -> str:
    normalized = _normalize_base_url(base_url, DEFAULT_ZHIPU_TTS_BASE_URL)
    if normalized.endswith("/audio/speech/") or normalized.endswith("/audio/speech"):
        return normalized.rstrip("/")
    return urljoin(normalized, "audio/speech")


def _build_browser_like_headers(base_url: str) -> dict[str, str]:
    normalized = _normalize_base_url(base_url, DEFAULT_ZHIPU_TTS_BASE_URL)
    parsed_base_url = urlparse(normalized)
    origin = ""
    referer = ""
    if parsed_base_url.scheme and parsed_base_url.netloc:
        origin = f"{parsed_base_url.scheme}://{parsed_base_url.netloc}"
        referer = f"{origin}/"

    headers = {
        "User-Agent": os.getenv("TTS_HTTP_USER_AGENT", "").strip() or DEFAULT_BROWSER_USER_AGENT,
    }
    if origin:
        headers["Origin"] = os.getenv("TTS_HTTP_ORIGIN", "").strip() or origin
    if referer:
        headers["Referer"] = os.getenv("TTS_HTTP_REFERER", "").strip() or referer
    return headers


def _get_zhipu_tts_config() -> Optional[dict]:
    api_key = (
        os.getenv("ZHIPU_TTS_API_KEY", "").strip()
        or os.getenv("TTS_API_KEY", "").strip()
        or os.getenv("ZHIPU_API_KEY", "").strip()
        or os.getenv("LLM_API_KEY", "").strip()
    )
    if not api_key:
        return None

    base_url = (
        os.getenv("ZHIPU_TTS_BASE_URL", "").strip()
        or os.getenv("TTS_BASE_URL", "").strip()
        or os.getenv("ZHIPU_BASE_URL", "").strip()
        or os.getenv("LLM_BASE_URL", "").strip()
        or DEFAULT_ZHIPU_TTS_BASE_URL
    )
    model = (
        os.getenv("ZHIPU_TTS_MODEL", "").strip()
        or os.getenv("TTS_MODEL", "").strip()
        or DEFAULT_ZHIPU_TTS_MODEL
    )
    default_voice = (
        os.getenv("ZHIPU_TTS_VOICE", "").strip()
        or os.getenv("TTS_VOICE", "").strip()
        or DEFAULT_ZHIPU_TTS_VOICE
    )
    endpoint = _build_zhipu_tts_endpoint(base_url)
    provider_name = "zhipu" if "bigmodel.cn" in endpoint else "openai_compatible"
    return {
        "provider": provider_name,
        "api_key": api_key,
        "base_url": _normalize_base_url(base_url, DEFAULT_ZHIPU_TTS_BASE_URL),
        "endpoint": endpoint,
        "model": model,
        "default_voice": default_voice,
    }


def _get_cloud_tts_route() -> dict:
    generic_url = os.getenv("CLOUD_TTS_URL", "").strip()
    if generic_url:
        return {
            "configured": True,
            "provider": "generic",
            "label": "通用云 TTS",
            "endpoint": generic_url,
        }

    zhipu_config = _get_zhipu_tts_config()
    if zhipu_config:
        return {
            "configured": True,
            "provider": zhipu_config["provider"],
            "label": "GLM-TTS",
            "endpoint": zhipu_config["endpoint"],
            "config": zhipu_config,
        }

    return {
        "configured": False,
        "provider": "none",
        "label": "",
        "endpoint": "",
    }


def _decode_possible_base64(value: str) -> bytes:
    text = (value or "").strip()
    if not text:
        return b""
    try:
        return base64.b64decode(text, validate=True)
    except Exception:
        return b""


def _extract_audio_bytes_from_response(raw_bytes: bytes, content_type: str = "") -> bytes:
    if not raw_bytes:
        return b""

    normalized_content_type = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_content_type.startswith("audio/") or normalized_content_type == "application/octet-stream":
        return raw_bytes

    try:
        decoded_text = raw_bytes.decode("utf-8").strip()
    except UnicodeDecodeError:
        return raw_bytes

    if not decoded_text:
        return b""

    try:
        parsed = json.loads(decoded_text)
    except ValueError:
        return _decode_possible_base64(decoded_text) or raw_bytes

    if isinstance(parsed, str):
        return _decode_possible_base64(parsed)

    if isinstance(parsed, dict):
        direct_audio = parsed.get("audio") or parsed.get("data") or parsed.get("content")
        if isinstance(direct_audio, str):
            return _decode_possible_base64(direct_audio)

        choices = parsed.get("choices")
        if isinstance(choices, list):
            fragments = []
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                delta = choice.get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str):
                    fragments.append(content)
            return _decode_possible_base64("".join(fragments))

    return b""


def _resolve_zhipu_tts_voice(voice_id: Optional[int]) -> str:
    if voice_id is None:
        voice_id = 0

    try:
        normalized_voice_id = int(voice_id)
    except (TypeError, ValueError):
        normalized_voice_id = 0

    env_override = os.getenv(f"ZHIPU_TTS_VOICE_{normalized_voice_id}", "").strip()
    if env_override:
        return env_override

    fallback_voice = os.getenv("ZHIPU_TTS_VOICE", "").strip() or DEFAULT_ZHIPU_TTS_VOICE
    return DEFAULT_ZHIPU_TTS_VOICE_MAP.get(normalized_voice_id, fallback_voice)


def _synthesize_with_zhipu_tts(
    config: dict,
    text: str,
    *,
    voice_speed: Optional[float] = None,
    voice_id: Optional[int] = None,
) -> str:
    payload = {
        "model": config.get("model") or DEFAULT_ZHIPU_TTS_MODEL,
        "input": text,
        "voice": _resolve_zhipu_tts_voice(voice_id),
        "response_format": DEFAULT_ZHIPU_TTS_RESPONSE_FORMAT,
        "speed": float(voice_speed or 1.0),
        "volume": DEFAULT_ZHIPU_TTS_VOLUME,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
        "Accept": "audio/wav, application/json",
    }
    headers.update(_build_browser_like_headers(config.get("base_url", "")))
    raw_bytes, content_type = _post_binary_json(
        config["endpoint"],
        payload,
        headers=headers,
        timeout=60,
    )
    audio_bytes = _extract_audio_bytes_from_response(raw_bytes, content_type=content_type)
    return base64.b64encode(audio_bytes).decode("utf-8") if audio_bytes else ""


def _predict_component_status(
    component_label: str,
    backend: str,
    import_error,
    model_present: bool,
    missing_files: list[str],
    cloud_configured: bool,
) -> dict:
    if backend == "disabled":
        return {"ready": False, "mode": "disabled", "reason": f"{component_label} 已显式禁用。"}

    if backend == "cloud":
        if cloud_configured:
            return {"ready": True, "mode": "cloud", "reason": ""}
        return {"ready": False, "mode": "cloud", "reason": f"{component_label} 云回退未配置。"}

    local_issue = ""
    if import_error:
        local_issue = f"{component_label} 本地依赖不可用：{import_error}"
    elif not model_present:
        if missing_files:
            local_issue = f"{component_label} 本地模型不完整：缺少 {missing_files[0]}"
        else:
            local_issue = f"{component_label} 本地模型未找到。"

    if not local_issue:
        return {"ready": True, "mode": "local", "reason": ""}

    if backend == "local":
        return {"ready": False, "mode": "local", "reason": local_issue}

    if cloud_configured:
        return {
            "ready": True,
            "mode": "cloud",
            "reason": f"{local_issue}，已切换到云回退。",
        }

    return {
        "ready": False,
        "mode": "local",
        "reason": f"{local_issue}，且未配置云回退。",
    }


def inspect_speech_runtime(args) -> dict:
    models_root = Path(getattr(args, "models_root", "./models")).expanduser().resolve()
    args.models_root = str(models_root)

    asr_backend = _resolve_backend_and_provider(
        "ASR_BACKEND",
        "ASR_PROVIDER",
        "auto",
        args,
        "asr_provider",
    )
    tts_backend = _resolve_backend_and_provider(
        "TTS_BACKEND",
        "TTS_PROVIDER",
        "auto",
        args,
        "tts_provider",
    )

    cloud_asr_configured = bool(os.getenv("CLOUD_ASR_URL", "").strip())
    cloud_tts_route = _get_cloud_tts_route()
    cloud_tts_configured = bool(cloud_tts_route["configured"])

    asr_model_state = _inspect_local_asr_model(args, models_root)
    tts_model_state = _inspect_local_tts_model(args, models_root)

    asr_prediction = _predict_component_status(
        "ASR",
        asr_backend,
        LOCAL_ASR_IMPORT_ERROR,
        asr_model_state["model_present"],
        asr_model_state["missing_files"],
        cloud_asr_configured,
    )
    tts_prediction = _predict_component_status(
        "TTS",
        tts_backend,
        LOCAL_TTS_IMPORT_ERROR,
        tts_model_state["model_present"],
        tts_model_state["missing_files"],
        cloud_tts_configured,
    )

    return {
        "models_root": str(models_root),
        "asr_provider": getattr(args, "asr_provider", "cpu"),
        "tts_provider": getattr(args, "tts_provider", "cpu"),
        "asr_backend": asr_backend,
        "tts_backend": tts_backend,
        "cloud_asr_configured": cloud_asr_configured,
        "cloud_tts_configured": cloud_tts_configured,
        "cloud_tts_provider": cloud_tts_route["provider"],
        "asr_model": getattr(args, "asr_model", "zipformer-bilingual"),
        "tts_model": getattr(args, "tts_model", "sherpa-onnx-vits-zh-ll"),
        "asr_model_dir": asr_model_state["model_dir"],
        "tts_model_dir": tts_model_state["model_dir"],
        "asr_model_present": asr_model_state["model_present"],
        "tts_model_present": tts_model_state["model_present"],
        "asr_missing_files": asr_model_state["missing_files"],
        "tts_missing_files": tts_model_state["missing_files"],
        "asr_ready": asr_prediction["ready"],
        "asr_mode": asr_prediction["mode"],
        "asr_reason": asr_prediction["reason"],
        "tts_ready": tts_prediction["ready"],
        "tts_mode": tts_prediction["mode"],
        "tts_reason": tts_prediction["reason"],
    }


@dataclass
class ASRResult:
    text: str
    finished: bool
    idx: int

    def to_dict(self):
        return {"text": self.text, "finished": self.finished, "idx": self.idx}


class CloudASRStream:
    def __init__(self, endpoint: str, sample_rate: int, language: str = "zh"):
        self.endpoint = endpoint
        self.sample_rate = sample_rate
        self.language = language
        self.buffer = bytearray()
        self.outbuf: asyncio.Queue = asyncio.Queue()
        self.control_queue: asyncio.Queue = asyncio.Queue()
        self.segment_id = 0
        self.is_closed = False
        self.worker_task: asyncio.Task | None = None

    async def write(self, pcm_bytes: bytes):
        if self.is_closed:
            return
        self.buffer.extend(pcm_bytes)

    async def start(self):
        if self.worker_task is None or self.worker_task.done():
            self.worker_task = asyncio.create_task(self._run_vad_worker())

    async def vad_touched(self):
        if self.is_closed:
            return
        self.control_queue.put_nowait("vad")

    async def _run_vad_worker(self):
        while not self.is_closed:
            signal = await self.control_queue.get()
            if signal is None:
                break
            if signal != "vad":
                continue

            if not self.buffer:
                self.outbuf.put_nowait(ASRResult("", True, -1))
                continue

            pcm_bytes = bytes(self.buffer)
            self.buffer.clear()

            try:
                wav_bytes = _pcm_to_wav(pcm_bytes=pcm_bytes, sample_rate=self.sample_rate)
                payload = {
                    "audio_base64": base64.b64encode(wav_bytes).decode("utf-8"),
                    "sample_rate": self.sample_rate,
                    "language": self.language,
                }
                loop = asyncio.get_running_loop()
                response = await loop.run_in_executor(
                    None,
                    lambda: _post_json(self.endpoint, payload, timeout=60),
                )
                if self.is_closed:
                    continue
                text = str(response.get("text", "")).strip()
                if text:
                    self.outbuf.put_nowait(ASRResult(text, True, self.segment_id))
                    self.segment_id += 1
                else:
                    self.outbuf.put_nowait(
                        ASRResult("云端识别没有返回内容，请先使用文字模式。", True, -1)
                    )
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                if self.is_closed:
                    continue
                self.outbuf.put_nowait(
                    ASRResult(f"云端识别失败，请先使用文字模式。{exc}", True, -1)
                )
                continue

            if not self.is_closed:
                self.outbuf.put_nowait(ASRResult("", True, -1))

    async def read(self):
        return await self.outbuf.get()

    async def close(self):
        self.is_closed = True
        self.control_queue.put_nowait(None)
        if self.worker_task and not self.worker_task.done():
            self.worker_task.cancel()
            try:
                await self.worker_task
            except asyncio.CancelledError:
                pass
        self.outbuf.put_nowait(None)


def _pcm_to_wav(pcm_bytes: bytes, sample_rate: int) -> bytes:
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm_bytes)
        return buffer.getvalue()


class SpeechService:
    def __init__(self):
        self.args = None
        self.runtime_snapshot = {}
        self.asr_status = {"ready": False, "mode": "disabled", "reason": "未初始化"}
        self.tts_status = {"ready": False, "mode": "disabled", "reason": "未初始化"}
        self.tts_active_mode = "disabled"
        self.tts_cloud_route = {"configured": False, "provider": "none", "label": "", "endpoint": ""}
        self.last_tts_error = ""

    def initialize(self, args):
        self.args = args
        self.runtime_snapshot = inspect_speech_runtime(args)
        self.asr_status = self._initialize_asr(args)
        self.tts_status = self._initialize_tts(args)
        self.tts_active_mode = self.tts_status["mode"]
        self.last_tts_error = ""

    def _initialize_asr(self, args) -> dict:
        backend = _resolve_backend_and_provider(
            "ASR_BACKEND",
            "ASR_PROVIDER",
            "auto",
            args,
            "asr_provider",
        )
        cloud_url = os.getenv("CLOUD_ASR_URL", "").strip()

        if backend == "disabled":
            return {"ready": False, "mode": "disabled", "reason": "ASR 已显式禁用。"}

        if backend in {"auto", "local"}:
            try:
                if LOCAL_ASR_IMPORT_ERROR:
                    raise LOCAL_ASR_IMPORT_ERROR
                ASREngineManager.initialize(samplerate=16000, args=args)
                return {"ready": True, "mode": "local", "reason": ""}
            except Exception as exc:
                if backend == "local":
                    return {"ready": False, "mode": "local", "reason": str(exc)}
                if cloud_url:
                    return {
                        "ready": True,
                        "mode": "cloud",
                        "reason": f"本地 ASR 初始化失败，已切云端回退: {exc}",
                    }
                return {
                    "ready": False,
                    "mode": "local",
                    "reason": f"本地 ASR 初始化失败，且未配置云端回退: {exc}",
                }

        if backend == "cloud":
            if cloud_url:
                return {"ready": True, "mode": "cloud", "reason": ""}
            return {"ready": False, "mode": "cloud", "reason": "CLOUD_ASR_URL 未配置。"}

        return {"ready": False, "mode": backend, "reason": f"未知 ASR_BACKEND: {backend}"}

    def _initialize_tts(self, args) -> dict:
        backend = _resolve_backend_and_provider(
            "TTS_BACKEND",
            "TTS_PROVIDER",
            "auto",
            args,
            "tts_provider",
        )
        self.tts_cloud_route = _get_cloud_tts_route()

        if backend == "disabled":
            return {"ready": False, "mode": "disabled", "reason": "TTS 已显式禁用。"}

        if backend in {"auto", "local"}:
            try:
                if LOCAL_TTS_IMPORT_ERROR:
                    raise LOCAL_TTS_IMPORT_ERROR
                TTSEngineManager.initialize(args=args)
                return {"ready": True, "mode": "local", "reason": ""}
            except Exception as exc:
                if backend == "local":
                    return {"ready": False, "mode": "local", "reason": str(exc)}
                if self.tts_cloud_route["configured"]:
                    return {
                        "ready": True,
                        "mode": "cloud",
                        "reason": (
                            f"本地 TTS 初始化失败，已切换到{self.tts_cloud_route['label']}回退: {exc}"
                        ),
                    }
                return {
                    "ready": False,
                    "mode": "local",
                    "reason": (
                        "本地 TTS 初始化失败，且未配置云端回退。"
                        "可设置 CLOUD_TTS_URL，或配置 ZHIPU_TTS_API_KEY / ZHIPU_API_KEY 使用 GLM-TTS。"
                        f" 原因: {exc}"
                    ),
                }

        if backend == "cloud":
            if self.tts_cloud_route["configured"]:
                return {
                    "ready": True,
                    "mode": "cloud",
                    "reason": f"当前 TTS 将使用{self.tts_cloud_route['label']}。",
                }
            return {
                "ready": False,
                "mode": "cloud",
                "reason": "未配置云端 TTS。可设置 CLOUD_TTS_URL，或配置 ZHIPU_TTS_API_KEY / ZHIPU_API_KEY 使用 GLM-TTS。",
            }

        return {"ready": False, "mode": backend, "reason": f"未知 TTS_BACKEND: {backend}"}

    def get_runtime_status(self) -> dict:
        snapshot = dict(self.runtime_snapshot)
        return {
            **snapshot,
            "asr_ready": bool(self.asr_status["ready"]),
            "asr_mode": self.asr_status["mode"],
            "asr_reason": self.asr_status["reason"],
            "tts_ready": bool(self.tts_status["ready"]),
            "tts_mode": self.tts_status["mode"],
            "tts_active_mode": self.tts_active_mode,
            "tts_reason": self.tts_status["reason"],
            "tts_last_error": self.last_tts_error,
        }

    def set_last_tts_error(self, message: str) -> None:
        self.last_tts_error = str(message or "").strip()

    async def _synthesize_with_cloud_route(
        self,
        cloud_route: dict,
        text: str,
        *,
        voice_speed: Optional[float] = None,
        voice_id: Optional[int] = None,
    ) -> str:
        if not cloud_route["configured"]:
            return ""

        if cloud_route.get("config"):
            try:
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(
                    None,
                    lambda: _synthesize_with_zhipu_tts(
                        cloud_route["config"],
                        text,
                        voice_speed=voice_speed,
                        voice_id=voice_id,
                    ),
                )
                self.last_tts_error = "" if result else "GLM-TTS 未返回可播放音频。"
                return result
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                self.last_tts_error = str(exc)
                return ""

        payload = {
            "text": text,
            "voice_id": voice_id or 0,
            "voice_speed": voice_speed or 1.0,
            "target_sample_rate": 16000,
        }
        try:
            loop = asyncio.get_running_loop()
            response = await loop.run_in_executor(
                None,
                lambda: _post_json(cloud_route["endpoint"], payload, timeout=60),
            )
            result = str(response.get("audio", "") or "")
            self.last_tts_error = "" if result else "云端 TTS 未返回 audio 字段。"
            return result
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            self.last_tts_error = str(exc)
            return ""

    async def synthesize(
        self, text: str, voice_speed: Optional[float] = None, voice_id: Optional[int] = None
    ) -> str:
        if not self.tts_status["ready"]:
            return ""
        if self.tts_status["mode"] == "local":
            local_error = ""
            try:
                result = await get_local_audio(text, voice_id=voice_id, voice_speed=voice_speed)
                if result:
                    self.tts_active_mode = "local"
                    self.last_tts_error = ""
                    return result
                local_error = "本地 TTS 未返回可播放音频。"
            except Exception as exc:
                local_error = str(exc)

            cloud_route = self.tts_cloud_route or _get_cloud_tts_route()
            if cloud_route["configured"]:
                result = await self._synthesize_with_cloud_route(
                    cloud_route,
                    text,
                    voice_speed=voice_speed,
                    voice_id=voice_id,
                )
                if result:
                    self.tts_active_mode = "cloud"
                    self.last_tts_error = ""
                    return result
                cloud_error = self.last_tts_error
                self.tts_active_mode = "local"
                self.last_tts_error = (
                    f"{local_error}；云回退也失败：{cloud_error}"
                    if local_error and cloud_error
                    else local_error or cloud_error
                )
                return ""

            self.tts_active_mode = "local"
            self.tts_status["reason"] = local_error or "本地 TTS 不可用。"
            self.last_tts_error = local_error or "本地 TTS 不可用。"
            return ""

        cloud_route = self.tts_cloud_route or _get_cloud_tts_route()
        result = await self._synthesize_with_cloud_route(
            cloud_route,
            text,
            voice_speed=voice_speed,
            voice_id=voice_id,
        )
        if result:
            self.tts_active_mode = "cloud"
            self.last_tts_error = ""
        else:
            self.tts_active_mode = "cloud"
        return result

    async def start_asr_stream(self, samplerate: int):
        if not self.asr_status["ready"]:
            return None
        if self.asr_status["mode"] == "local":
            return await start_local_asr_stream(samplerate, self.args)

        cloud_url = os.getenv("CLOUD_ASR_URL", "").strip()
        if not cloud_url:
            return None
        stream = CloudASRStream(
            endpoint=cloud_url,
            sample_rate=samplerate,
            language=getattr(self.args, "asr_lang", "zh"),
        )
        await stream.start()
        return stream

    def cleanup(self):
        if ASREngineManager:
            try:
                ASREngineManager.reset(cleanup_engine=True)
            except Exception:
                logger.debug("speech: failed to reset ASR engine manager", exc_info=True)
        if TTSEngineManager:
            try:
                TTSEngineManager.reset(clear_cache=True)
            except Exception:
                logger.debug("speech: failed to reset TTS engine manager", exc_info=True)


_speech_service = SpeechService()


def initialize_speech(args):
    _speech_service.initialize(args)


def inspect_runtime(args) -> dict:
    return inspect_speech_runtime(args)


def get_speech_runtime_status() -> dict:
    return _speech_service.get_runtime_status()


def set_last_tts_error(message: str) -> None:
    _speech_service.set_last_tts_error(message)


async def synthesize_speech(
    text: str, voice_speed: Optional[float] = None, voice_id: Optional[int] = None
) -> str:
    return await _speech_service.synthesize(text, voice_speed=voice_speed, voice_id=voice_id)


async def start_managed_asr_stream(samplerate: int):
    return await _speech_service.start_asr_stream(samplerate)


def cleanup_speech():
    _speech_service.cleanup()
