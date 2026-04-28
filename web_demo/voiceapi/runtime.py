from __future__ import annotations

try:
    from .knowledge_base import get_kb
    from .llm import (
        get_runtime_status as get_llm_runtime_status,
        get_session_registry_status,
    )
    from .runtime_state import get_runtime_state_snapshot
    from .speech import get_speech_runtime_status, inspect_runtime
except ImportError:
    from knowledge_base import get_kb
    from llm import get_runtime_status as get_llm_runtime_status, get_session_registry_status
    from runtime_state import get_runtime_state_snapshot
    from speech import get_speech_runtime_status, inspect_runtime


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _is_tts_effectively_ready(runtime: dict) -> bool:
    return bool(runtime.get("tts_ready")) and not bool(runtime.get("tts_last_error"))


def _derive_runtime_mode(runtime: dict) -> tuple[str, str]:
    asr_ready = bool(runtime.get("asr_ready"))
    tts_ready = _is_tts_effectively_ready(runtime)
    asr_mode = runtime.get("asr_mode", "disabled")
    tts_mode = runtime.get("tts_mode", "disabled")

    if asr_ready and tts_ready and asr_mode == "local" and tts_mode == "local":
        return "完整语音", "语音输入与语音播报均已就绪，可以完成完整对话闭环。"

    if asr_ready and not tts_ready and asr_mode == "local":
        return "语音输入", "语音输入已可用，当前回答将以文字呈现为主。"

    if asr_ready and ("cloud" in {asr_mode, tts_mode} or tts_ready):
        if tts_ready:
            return "语音讲解", "当前语音链路已接入云端能力，仍可完成语音讲解。"
        return "语音输入", "当前语音输入依赖云端能力，回答将以文字呈现为主。"

    if tts_ready:
        return "文本讲解", "当前建议使用文字输入，回答可继续语音播报。"

    return "文本问答", "当前将以文字问答方式工作。"


def _build_runtime_guidance(runtime: dict) -> dict:
    blocking_issues: list[str] = []
    warnings: list[str] = []
    recommended_actions: list[str] = []
    asr_backend = runtime.get("asr_backend", "auto")
    tts_backend = runtime.get("tts_backend", "auto")
    local_asr_expected = asr_backend in {"auto", "local"}
    local_tts_expected = tts_backend in {"auto", "local"}
    tts_ready = _is_tts_effectively_ready(runtime)

    if not runtime.get("asr_ready"):
        _append_unique(blocking_issues, runtime.get("asr_reason", "ASR 当前不可用。"))
    elif runtime.get("asr_mode") == "cloud":
        _append_unique(warnings, "ASR 当前正在使用云回退。")

    if not tts_ready:
        if runtime.get("tts_last_error"):
            _append_unique(
                blocking_issues,
                "语音播报最近一次调用未成功完成，当前将回到静音输出。",
            )
        _append_unique(blocking_issues, runtime.get("tts_reason", "TTS 当前不可用。"))
    elif runtime.get("tts_mode") == "cloud":
        _append_unique(warnings, "TTS 当前正在使用云回退。")
    if runtime.get("tts_last_error"):
        _append_unique(warnings, f"TTS 最近一次调用失败：{runtime['tts_last_error']}")

    if not runtime.get("provider_configured"):
        _append_unique(warnings, "当前未配置真实 GLM provider，对话会使用 mock 或 fallback。")
        _append_unique(
            recommended_actions,
            "设置 ZHIPU_API_KEY / ZHIPU_MODEL，切换到真实 GLM 对话。",
        )
    elif runtime.get("llm_mode") != "provider":
        _append_unique(warnings, "GLM provider 已配置，但当前仍未进入真实 provider 模式。")

    if runtime.get("knowledge_backend") == "tfidf":
        _append_unique(warnings, "知识库当前使用 TF-IDF 回退检索。")

    if not runtime.get("persistence_ready"):
        _append_unique(
            warnings,
            runtime.get("persistence_error", "当前无法启用 SQLite 会话持久化。"),
        )
        _append_unique(
            recommended_actions,
            "检查 DB_PATH 是否可写，确保单机试点能在重启后恢复会话。",
        )

    if local_asr_expected and not runtime.get("asr_model_present"):
        _append_unique(
            recommended_actions,
            f"将 ASR 模型解压到 {runtime.get('asr_model_dir', runtime.get('models_root', 'models'))}。",
        )
    if local_tts_expected and not runtime.get("tts_model_present"):
        _append_unique(
            recommended_actions,
            f"将 TTS 模型解压到 {runtime.get('tts_model_dir', runtime.get('models_root', 'models'))}。",
        )

    if (
        asr_backend in {"auto", "local"}
        and not runtime.get("cloud_asr_configured")
        and not runtime.get("asr_ready")
    ):
        _append_unique(
            recommended_actions,
            "设置 CLOUD_ASR_URL，作为本地 ASR 不可用时的云回退。",
        )
    if (
        tts_backend in {"auto", "local"}
        and not runtime.get("cloud_tts_configured")
        and not runtime.get("tts_ready")
    ):
        _append_unique(
            recommended_actions,
            "设置 CLOUD_TTS_URL，或配置 ZHIPU_TTS_API_KEY / ZHIPU_API_KEY，作为本地 TTS 不可用时的云回退。",
        )

    if runtime.get("cloud_asr_configured") and runtime.get("asr_mode") == "cloud":
        _append_unique(warnings, "本地 ASR 尚未稳定可用，当前主要依赖云语音输入。")
    if runtime.get("cloud_tts_configured") and runtime.get("tts_mode") == "cloud":
        if runtime.get("cloud_tts_provider") == "zhipu":
            _append_unique(warnings, "本地 TTS 尚未稳定可用，当前主要依赖 GLM-TTS 云播报。")
        else:
            _append_unique(warnings, "本地 TTS 尚未稳定可用，当前主要依赖云语音播报。")

    return {
        "blocking_issues": blocking_issues,
        "warnings": warnings,
        "recommended_actions": recommended_actions,
    }


def _build_kb_runtime(include_kb: bool) -> dict:
    if include_kb:
        return get_kb().get_runtime_status()
    return {
        "ready": False,
        "backend": "skipped",
        "reason": "检查模式未初始化知识库。",
        "pdf_supported": False,
        "documents": 0,
    }


def build_runtime_status(args=None, include_kb: bool = True, use_live_runtime: bool = True) -> dict:
    llm_runtime = get_llm_runtime_status()
    session_runtime = get_session_registry_status()
    speech_runtime = (
        get_speech_runtime_status() if use_live_runtime or args is None else inspect_runtime(args)
    )
    kb_runtime = _build_kb_runtime(include_kb)
    runtime_state = get_runtime_state_snapshot()

    runtime = {
        **speech_runtime,
        "llm_mode": llm_runtime["mode"],
        "llm_source": llm_runtime["source"],
        "llm_model": llm_runtime["model"],
        "embedding_model": llm_runtime["embedding_model"],
        "provider_configured": llm_runtime["provider_configured"],
        "embedding_available": llm_runtime["embedding_available"],
        "personas": llm_runtime["personas"],
        "streaming_strategy": "pipeline",
        "knowledge_ready": kb_runtime["ready"],
        "knowledge_backend": kb_runtime["backend"],
        "knowledge_reason": kb_runtime["reason"],
        "knowledge_documents": kb_runtime["documents"],
        "pdf_supported": kb_runtime["pdf_supported"],
        "db_path": session_runtime["db_path"],
        "session_persistence": session_runtime["session_persistence"],
        "persistence_ready": session_runtime["persistence_ready"],
        "persistence_error": session_runtime["persistence_error"],
        "session_count": session_runtime["session_count"],
        "log_path": runtime_state["log_path"],
        "latency": runtime_state["latency"],
        "last_errors": runtime_state["last_errors"],
    }

    if runtime.get("tts_last_error"):
        runtime["tts_ready"] = False
        runtime["tts_reason"] = "语音播报服务暂未完成配置。"

    runtime_mode, runtime_mode_detail = _derive_runtime_mode(runtime)
    runtime["runtime_mode"] = runtime_mode
    runtime["runtime_mode_detail"] = runtime_mode_detail
    runtime.update(_build_runtime_guidance(runtime))
    return runtime


def build_health_status() -> dict:
    runtime = build_runtime_status()
    degraded = []

    if runtime["llm_mode"] != "provider":
        degraded.append("llm")
    if not runtime["asr_ready"]:
        degraded.append("asr")
    if not _is_tts_effectively_ready(runtime):
        degraded.append("tts")
    if runtime["knowledge_backend"] == "tfidf":
        degraded.append("knowledge")
    if not runtime["persistence_ready"]:
        degraded.append("persistence")

    status = "ok" if not degraded else "degraded"
    provider_summary = (
        "ready"
        if runtime["llm_mode"] == "provider"
        else "not_configured"
        if not runtime["provider_configured"]
        else "fallback"
    )
    speech_summary = (
        f"asr:{runtime['asr_mode']}|tts:{runtime['tts_mode']}"
        if runtime["asr_ready"] or runtime["tts_ready"]
        else "text_only"
    )
    return {
        "status": status,
        "degraded_components": degraded,
        "blocking_issues": runtime["blocking_issues"],
        "persistence_ready": runtime["persistence_ready"],
        "speech_ready_summary": speech_summary,
        "provider_ready_summary": provider_summary,
        "runtime": runtime,
    }
