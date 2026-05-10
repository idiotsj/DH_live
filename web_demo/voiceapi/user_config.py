from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional


DEFAULT_ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEFAULT_ZHIPU_MODEL = "glm-5"
DEFAULT_ZHIPU_TTS_MODEL = "glm-tts"
DEFAULT_DIALOG_API_PATH = "/eb_stream"
DEFAULT_ASR_WS_PATH = "/asr?samplerate=16000"
DEFAULT_USER_CONFIG_PATH = Path(__file__).resolve().parents[2] / "user_settings.json"
SECRET_CONFIG_FIELDS = {
    "chat_api_key",
    "zhipu_api_key",
    "llm_api_key",
    "zhipu_tts_api_key",
    "tts_api_key",
}
PERSISTED_USER_CONFIG_FIELDS = (
    "public_base_url",
    "dialog_api_url",
    "asr_ws_url",
    "chat_provider",
    "chat_api_key",
    "chat_base_url",
    "chat_model",
    "demo_llm_mode",
    "cloud_asr_url",
    "cloud_tts_url",
    "zhipu_tts_api_key",
    "zhipu_tts_base_url",
    "zhipu_tts_model",
    "tts_api_key",
    "tts_base_url",
    "tts_model",
)

USER_CONFIG_FIELDS = {
    "public_base_url": "",
    "dialog_api_url": "",
    "asr_ws_url": "",
    "chat_provider": "zhipu",
    "chat_api_key": "",
    "chat_base_url": DEFAULT_ZHIPU_BASE_URL,
    "chat_model": DEFAULT_ZHIPU_MODEL,
    "llm_provider": "auto",
    "demo_llm_mode": "auto",
    "zhipu_api_key": "",
    "zhipu_base_url": DEFAULT_ZHIPU_BASE_URL,
    "zhipu_model": DEFAULT_ZHIPU_MODEL,
    "llm_api_key": "",
    "llm_base_url": "",
    "llm_model": "",
    "cloud_asr_url": "",
    "cloud_tts_url": "",
    "zhipu_tts_api_key": "",
    "zhipu_tts_base_url": DEFAULT_ZHIPU_BASE_URL,
    "zhipu_tts_model": DEFAULT_ZHIPU_TTS_MODEL,
    "tts_api_key": "",
    "tts_base_url": "",
    "tts_model": "",
}

ENV_ALIAS_MAP = {
    "PUBLIC_BASE_URL": "public_base_url",
    "DIALOG_API_URL": "dialog_api_url",
    "ASR_WS_URL": "asr_ws_url",
    "LLM_PROVIDER": "llm_provider",
    "DEMO_LLM_MODE": "demo_llm_mode",
    "ZHIPU_API_KEY": "zhipu_api_key",
    "ZHIPU_BASE_URL": "zhipu_base_url",
    "ZHIPU_MODEL": "zhipu_model",
    "LLM_API_KEY": "llm_api_key",
    "LLM_BASE_URL": "llm_base_url",
    "LLM_MODEL": "llm_model",
    "CLOUD_ASR_URL": "cloud_asr_url",
    "CLOUD_TTS_URL": "cloud_tts_url",
    "ZHIPU_TTS_API_KEY": "zhipu_tts_api_key",
    "ZHIPU_TTS_BASE_URL": "zhipu_tts_base_url",
    "ZHIPU_TTS_MODEL": "zhipu_tts_model",
    "TTS_API_KEY": "tts_api_key",
    "TTS_BASE_URL": "tts_base_url",
    "TTS_MODEL": "tts_model",
}

_CACHE_LOCK = threading.Lock()
_CONFIG_CACHE: Optional[dict] = None
_CONFIG_MTIME: Optional[int] = None
_ENV_BASELINE_CONFIG: Optional[dict] = None
_ENV_BASELINE_SOURCE_KEY: Optional[str] = None


def get_user_config_path() -> Path:
    env_value = os.getenv("USER_CONFIG_PATH", "").strip()
    if env_value:
        return Path(env_value).expanduser().resolve()
    return DEFAULT_USER_CONFIG_PATH


def _normalize_string(value, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _sanitize_user_config(data: Optional[dict], *, fill_defaults: bool = True) -> dict:
    normalized = dict(USER_CONFIG_FIELDS) if fill_defaults else {}
    if not isinstance(data, dict):
        return normalized

    for key, default in USER_CONFIG_FIELDS.items():
        if key not in data:
            continue
        value = _normalize_string(data.get(key), default)
        if key in {"chat_provider"}:
            value = value.lower() or default
            if value not in {"zhipu", "generic"}:
                value = default
        elif key in {"llm_provider"}:
            value = value.lower() or default
            if value not in {"auto", "zhipu", "generic"}:
                value = default
        elif key in {"demo_llm_mode"}:
            value = value.lower() or default
            if value not in {"auto", "mock", "provider"}:
                value = default
        normalized[key] = value or default

    return normalized


def _read_user_config_from_disk() -> dict:
    path = get_user_config_path()
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return _sanitize_user_config(payload, fill_defaults=False)


def _detect_chat_provider(config: dict) -> str:
    if "chat_provider" in config:
        explicit_provider = _normalize_string(config.get("chat_provider", "")).lower()
    else:
        explicit_provider = ""
    if explicit_provider in {"zhipu", "generic"}:
        return explicit_provider

    legacy_provider = _normalize_string(config.get("llm_provider", "")).lower()
    if legacy_provider in {"zhipu", "generic"}:
        return legacy_provider

    if any(
        _normalize_string(config.get(key, ""))
        for key in ("llm_api_key", "llm_base_url", "llm_model")
    ) and not _normalize_string(config.get("zhipu_api_key", "")):
        return "generic"

    return "zhipu"


def _hydrate_chat_fields(config: dict) -> dict:
    raw_config = dict(config or {})
    provider = _detect_chat_provider(raw_config)
    hydrated = {
        **USER_CONFIG_FIELDS,
        **raw_config,
    }
    hydrated["chat_provider"] = provider

    if provider == "generic":
        hydrated["chat_api_key"] = (
            _normalize_string(raw_config.get("chat_api_key", ""))
            or _normalize_string(raw_config.get("llm_api_key", ""))
        )
        hydrated["chat_base_url"] = (
            _normalize_string(raw_config.get("chat_base_url", ""))
            or _normalize_string(raw_config.get("llm_base_url", ""))
            or DEFAULT_ZHIPU_BASE_URL
        )
        hydrated["chat_model"] = (
            _normalize_string(raw_config.get("chat_model", ""))
            or _normalize_string(raw_config.get("llm_model", ""))
            or DEFAULT_ZHIPU_MODEL
        )
    else:
        hydrated["chat_api_key"] = (
            _normalize_string(raw_config.get("chat_api_key", ""))
            or _normalize_string(raw_config.get("zhipu_api_key", ""))
        )
        hydrated["chat_base_url"] = (
            _normalize_string(raw_config.get("chat_base_url", ""))
            or _normalize_string(raw_config.get("zhipu_base_url", ""))
            or DEFAULT_ZHIPU_BASE_URL
        )
        hydrated["chat_model"] = (
            _normalize_string(raw_config.get("chat_model", ""))
            or _normalize_string(raw_config.get("zhipu_model", ""))
            or DEFAULT_ZHIPU_MODEL
        )

    return hydrated


def _materialize_legacy_llm_fields(config: dict) -> dict:
    return _materialize_legacy_llm_fields_with_defaults(config, include_defaults=True)


def _materialize_legacy_llm_fields_with_defaults(config: dict, *, include_defaults: bool) -> dict:
    materialized = dict(config)
    provider = _detect_chat_provider(materialized)
    materialized["chat_provider"] = provider
    materialized["llm_provider"] = provider

    chat_api_key = _normalize_string(materialized.get("chat_api_key", ""))
    chat_base_url = _normalize_string(materialized.get("chat_base_url", ""))
    chat_model = _normalize_string(materialized.get("chat_model", ""))

    if provider == "generic":
        materialized["llm_api_key"] = chat_api_key
        materialized["llm_base_url"] = chat_base_url or (DEFAULT_ZHIPU_BASE_URL if include_defaults else "")
        materialized["llm_model"] = chat_model or (DEFAULT_ZHIPU_MODEL if include_defaults else "")
        materialized["zhipu_api_key"] = ""
        materialized["zhipu_base_url"] = DEFAULT_ZHIPU_BASE_URL if include_defaults else ""
        materialized["zhipu_model"] = DEFAULT_ZHIPU_MODEL if include_defaults else ""
    else:
        materialized["zhipu_api_key"] = chat_api_key
        materialized["zhipu_base_url"] = chat_base_url or (DEFAULT_ZHIPU_BASE_URL if include_defaults else "")
        materialized["zhipu_model"] = chat_model or (DEFAULT_ZHIPU_MODEL if include_defaults else "")
        materialized["llm_api_key"] = ""
        materialized["llm_base_url"] = ""
        materialized["llm_model"] = ""

    return materialized


def _project_persisted_user_config(config: dict) -> dict:
    return {
        key: _normalize_string(config.get(key), USER_CONFIG_FIELDS.get(key, ""))
        for key in PERSISTED_USER_CONFIG_FIELDS
    }


def _prune_user_config_for_disk(config: dict) -> dict:
    pruned = {}
    for key in PERSISTED_USER_CONFIG_FIELDS:
        value = _normalize_string(config.get(key), USER_CONFIG_FIELDS.get(key, ""))
        default = USER_CONFIG_FIELDS.get(key, "")
        if key in SECRET_CONFIG_FIELDS:
            if value:
                pruned[key] = value
            continue
        if not value:
            continue
        if value == default:
            continue
        pruned[key] = value
    return pruned


def _read_explicit_env_alias_values(source: Optional[dict] = None) -> dict:
    env_source = os.environ if source is None else source
    values = {}
    for env_name, config_key in ENV_ALIAS_MAP.items():
        value = _normalize_string(env_source.get(env_name, ""), "")
        if value:
            values[config_key] = value
    return values


def _build_runtime_config_from_env(source: Optional[dict] = None) -> dict:
    env_values = _read_explicit_env_alias_values(source=source)
    return _materialize_legacy_llm_fields_with_defaults(
        _build_effective_user_config(overrides=env_values),
        include_defaults=False,
    )


def _build_effective_user_config(base_config: Optional[dict] = None, overrides: Optional[dict] = None) -> dict:
    merged = {}
    if base_config:
        merged.update(base_config)
    if overrides:
        merged.update(overrides)
    merged = _sanitize_user_config(merged, fill_defaults=False)
    return _hydrate_chat_fields(merged)


def _build_effective_user_config_from_current_runtime() -> dict:
    return _build_effective_user_config(base_config=_build_runtime_config_from_env())


def _get_environment_baseline() -> dict:
    global _ENV_BASELINE_CONFIG, _ENV_BASELINE_SOURCE_KEY

    source_key = str(get_user_config_path())
    if _ENV_BASELINE_CONFIG is None or _ENV_BASELINE_SOURCE_KEY != source_key:
        _ENV_BASELINE_CONFIG = _build_runtime_config_from_env()
        _ENV_BASELINE_SOURCE_KEY = source_key
    return dict(_ENV_BASELINE_CONFIG)


def load_user_config_overrides(*, force_reload: bool = False) -> dict:
    global _CONFIG_CACHE, _CONFIG_MTIME

    path = get_user_config_path()
    try:
        current_mtime = path.stat().st_mtime_ns
    except FileNotFoundError:
        current_mtime = None

    with _CACHE_LOCK:
        if not force_reload and _CONFIG_CACHE is not None and _CONFIG_MTIME == current_mtime:
            return dict(_CONFIG_CACHE)

        overrides = _read_user_config_from_disk()
        _CONFIG_CACHE = overrides
        _CONFIG_MTIME = current_mtime
        return dict(overrides)


def load_user_config(*, force_reload: bool = False) -> dict:
    overrides = load_user_config_overrides(force_reload=force_reload)
    return _build_effective_user_config(overrides=overrides)


def save_user_config(data: dict) -> dict:
    global _CONFIG_CACHE, _CONFIG_MTIME

    existing_overrides = load_user_config_overrides(force_reload=True)
    incoming = _sanitize_user_config(data, fill_defaults=False)
    merged = dict(existing_overrides)
    for key, value in incoming.items():
        if key in SECRET_CONFIG_FIELDS and not value:
            continue
        merged[key] = value

    config = _hydrate_chat_fields(merged)
    config = _project_persisted_user_config(config)
    config = _prune_user_config_for_disk(config)
    path = get_user_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    with _CACHE_LOCK:
        _CONFIG_CACHE = dict(config)
        try:
            _CONFIG_MTIME = path.stat().st_mtime_ns
        except FileNotFoundError:
            _CONFIG_MTIME = None
    return dict(config)


def apply_user_config_to_environment(config: Optional[dict] = None) -> dict:
    base_config = _get_environment_baseline()
    overrides = load_user_config_overrides() if config is None else _sanitize_user_config(config, fill_defaults=False)
    effective_config = _build_effective_user_config(base_config=base_config, overrides=overrides)
    materialized = _materialize_legacy_llm_fields_with_defaults(effective_config, include_defaults=False)
    for env_name, config_key in ENV_ALIAS_MAP.items():
        os.environ[env_name] = _normalize_string(materialized.get(config_key), "")
    return dict(materialized)


def apply_saved_user_config_to_environment(*, force_reload: bool = False) -> dict:
    overrides = load_user_config_overrides(force_reload=force_reload)
    return apply_user_config_to_environment(overrides)


def get_config_value(env_name: str, default: str = "") -> str:
    config_key = ENV_ALIAS_MAP.get(env_name)
    if config_key:
        overrides = load_user_config_overrides()
        if config_key in overrides:
            override_value = _normalize_string(overrides.get(config_key), "")
            if override_value:
                return override_value
    return os.getenv(env_name, "").strip() or default


def read_public_ai_config() -> dict:
    llm_provider = get_config_value("LLM_PROVIDER", "auto").lower() or "auto"
    llm_api_key = get_config_value("ZHIPU_API_KEY") or get_config_value("LLM_API_KEY")
    llm_base_url = (
        get_config_value("ZHIPU_BASE_URL")
        or get_config_value("LLM_BASE_URL")
        or DEFAULT_ZHIPU_BASE_URL
    )
    llm_model = (
        get_config_value("ZHIPU_MODEL")
        or get_config_value("LLM_MODEL")
        or DEFAULT_ZHIPU_MODEL
    )

    tts_api_key = (
        get_config_value("ZHIPU_TTS_API_KEY")
        or get_config_value("TTS_API_KEY")
        or get_config_value("ZHIPU_API_KEY")
        or get_config_value("LLM_API_KEY")
    )
    tts_base_url = (
        get_config_value("ZHIPU_TTS_BASE_URL")
        or get_config_value("TTS_BASE_URL")
        or get_config_value("ZHIPU_BASE_URL")
        or get_config_value("LLM_BASE_URL")
        or DEFAULT_ZHIPU_BASE_URL
    )
    tts_model = (
        get_config_value("ZHIPU_TTS_MODEL")
        or get_config_value("TTS_MODEL")
        or DEFAULT_ZHIPU_TTS_MODEL
    )

    return {
        "llm_provider": llm_provider,
        "llm_api_key_configured": bool(llm_api_key),
        "llm_base_url": llm_base_url,
        "llm_model": llm_model,
        "cloud_asr_url": get_config_value("CLOUD_ASR_URL"),
        "cloud_tts_url": get_config_value("CLOUD_TTS_URL"),
        "tts_api_key_configured": bool(tts_api_key),
        "tts_base_url": tts_base_url,
        "tts_model": tts_model,
    }


def build_frontend_runtime_config(request_base_url: Optional[str] = None) -> dict:
    public_base_url = get_config_value("PUBLIC_BASE_URL")
    base_url = public_base_url.rstrip("/") if public_base_url else ""
    if not base_url and request_base_url:
        base_url = str(request_base_url).rstrip("/")

    dialog_api_url = get_config_value("DIALOG_API_URL")
    if not dialog_api_url:
        dialog_api_url = f"{base_url}{DEFAULT_DIALOG_API_PATH}" if base_url else DEFAULT_DIALOG_API_PATH

    asr_ws_url = get_config_value("ASR_WS_URL")
    if not asr_ws_url:
        if base_url.startswith("https://"):
            asr_ws_url = f"wss://{base_url[len('https://'):]}{DEFAULT_ASR_WS_PATH}"
        elif base_url.startswith("http://"):
            asr_ws_url = f"ws://{base_url[len('http://'):]}{DEFAULT_ASR_WS_PATH}"
        else:
            asr_ws_url = DEFAULT_ASR_WS_PATH

    return {
        "public_base_url": base_url,
        "dialog_api_url": dialog_api_url,
        "asr_ws_url": asr_ws_url,
    }


def build_user_config_payload(request_base_url: Optional[str] = None) -> dict:
    config = _build_effective_user_config_from_current_runtime()
    frontend_runtime = build_frontend_runtime_config(request_base_url=request_base_url)
    payload = {
        **config,
        "config_path": str(get_user_config_path()),
        "dialog_api_url_effective": frontend_runtime["dialog_api_url"],
        "asr_ws_url_effective": frontend_runtime["asr_ws_url"],
        "public_base_url_effective": frontend_runtime["public_base_url"],
        "chat_api_key_configured": bool(config.get("chat_api_key")),
        "zhipu_api_key_configured": bool(config.get("zhipu_api_key")),
        "llm_api_key_configured": bool(config.get("llm_api_key")),
        "zhipu_tts_api_key_configured": bool(config.get("zhipu_tts_api_key")),
        "tts_api_key_configured": bool(config.get("tts_api_key")),
    }
    for key in SECRET_CONFIG_FIELDS:
        if key in payload:
            payload[key] = ""
    return payload
