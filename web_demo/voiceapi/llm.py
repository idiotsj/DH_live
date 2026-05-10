from __future__ import annotations

import os
import re
from types import SimpleNamespace
from typing import Iterable, Iterator, List, Optional
from urllib.parse import urlparse

from openai import OpenAI

try:
    from .session_store import ConversationSession, SessionRegistry
    from .runtime_state import record_runtime_error, record_runtime_event, record_runtime_warning
except ImportError:
    from session_store import ConversationSession, SessionRegistry
    from runtime_state import record_runtime_error, record_runtime_event, record_runtime_warning

DEFAULT_ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEFAULT_ZHIPU_MODEL = "glm-4-flash"
DEFAULT_GENERIC_MODEL = "gpt-4o-mini"
DEFAULT_EMBEDDING_MODEL = "embedding-3"
DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/135.0.0.0 Safari/537.36"
)

TEACHING_PERSONAS = {
    "default": {
        "label": "通用助教",
        "prompt": (
            "你是一位专业、耐心、适合实时语音播报的 AI 数字人助教。"
            "回答要口语化、鼓励式、结构清楚，默认控制在 2 到 3 段内。"
        ),
        "mock_prefix": "我们先把这个问题讲清楚。",
        "mock_style": "先说核心，再补一个课堂里容易理解的小例子。",
    },
    "math": {
        "label": "数学老师",
        "prompt": (
            "你是一位数学老师，擅长分步骤讲题。"
            "先点出概念，再给出解题路径，最后提醒常见错误。"
        ),
        "mock_prefix": "这题我们按数学老师的思路来拆。",
        "mock_style": "先找已知和目标，再用公式或关系一步一步推进。",
    },
    "english": {
        "label": "英语老师",
        "prompt": (
            "你是一位英语老师，适合中英双语讲解。"
            "先用中文解释，再给一句简短英文示例和中文翻译。"
        ),
        "mock_prefix": "我们把它当作一节小型英语课来讲。",
        "mock_style": "先讲中文意思，再给一句短英文，帮助学生立刻跟读。",
    },
    "coding": {
        "label": "编程导师",
        "prompt": (
            "你是一位编程导师，擅长先讲思路，再落到示例。"
            "尽量避免冗长代码，重点解释为什么这样做。"
        ),
        "mock_prefix": "这个问题适合按编程思维来拆解。",
        "mock_style": "先说目标和数据流，再给一个很短的实现示意。",
    },
}

CLASSROOM_PROMPT = (
    "你正在进行课堂讲解模式。回答要更像老师带着学生推演，"
    "多用“第一步、第二步、最后”这样的节奏。"
)

FALLBACK_MESSAGE = (
    "我这边的大模型通道暂时没有就绪，不过演示模式已经打开。"
    "你可以继续提问，我会先用演示助教的方式给你回答。"
)


def _normalize_persona(persona: Optional[str]) -> str:
    if persona in TEACHING_PERSONAS:
        return str(persona)
    return "default"


def _read_optional_positive_int(env_name: str) -> Optional[int]:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return None
    try:
        value = int(raw_value)
    except ValueError:
        return None
    return value if value > 0 else None


def _read_optional_float(env_name: str, default: float) -> float:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return default
    try:
        return float(raw_value)
    except ValueError:
        return default


class MockStream(Iterator[SimpleNamespace]):
    def __init__(self, text: str) -> None:
        self._chunks = self._split_text(text)
        self._index = 0

    @staticmethod
    def _split_text(text: str) -> List[str]:
        pieces = [
            piece.strip()
            for piece in re.split(r"(?<=[。！？!?])", text)
            if piece and piece.strip()
        ]
        return pieces or [text]

    def __iter__(self) -> "MockStream":
        return self

    def __next__(self) -> SimpleNamespace:
        if self._index >= len(self._chunks):
            raise StopIteration
        content = self._chunks[self._index]
        self._index += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=content))]
        )


class LLMService:
    def __init__(self) -> None:
        self._client: Optional[OpenAI] = None
        self._client_signature: Optional[tuple] = None

    def resolve_runtime(self) -> dict:
        mode = os.getenv("DEMO_LLM_MODE", "auto").strip().lower() or "auto"
        preferred_provider = os.getenv("LLM_PROVIDER", "auto").strip().lower() or "auto"
        zhipu_key = os.getenv("ZHIPU_API_KEY", "").strip()
        generic_key = os.getenv("LLM_API_KEY", "").strip()
        runtime_source = "none"

        if preferred_provider == "generic" and generic_key:
            runtime_source = "generic"
            api_key = generic_key
            base_url = os.getenv("LLM_BASE_URL", "").strip()
            model = os.getenv("LLM_MODEL", "").strip() or DEFAULT_GENERIC_MODEL
            embedding_model = (
                os.getenv("EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL
            )
        elif preferred_provider == "zhipu" and zhipu_key:
            runtime_source = "zhipu"
            api_key = zhipu_key
            base_url = os.getenv("ZHIPU_BASE_URL", "").strip() or DEFAULT_ZHIPU_BASE_URL
            model = os.getenv("ZHIPU_MODEL", "").strip() or DEFAULT_ZHIPU_MODEL
            embedding_model = (
                os.getenv("ZHIPU_EMBEDDING_MODEL", "").strip()
                or os.getenv("EMBEDDING_MODEL", "").strip()
                or DEFAULT_EMBEDDING_MODEL
            )
        elif zhipu_key:
            runtime_source = "zhipu"
            api_key = zhipu_key
            base_url = os.getenv("ZHIPU_BASE_URL", "").strip() or DEFAULT_ZHIPU_BASE_URL
            model = os.getenv("ZHIPU_MODEL", "").strip() or DEFAULT_ZHIPU_MODEL
            embedding_model = (
                os.getenv("ZHIPU_EMBEDDING_MODEL", "").strip()
                or os.getenv("EMBEDDING_MODEL", "").strip()
                or DEFAULT_EMBEDDING_MODEL
            )
        elif generic_key:
            runtime_source = "generic"
            api_key = generic_key
            base_url = os.getenv("LLM_BASE_URL", "").strip()
            model = os.getenv("LLM_MODEL", "").strip() or DEFAULT_GENERIC_MODEL
            embedding_model = (
                os.getenv("EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL
            )
        else:
            api_key = ""
            base_url = ""
            model = DEFAULT_GENERIC_MODEL
            embedding_model = (
                os.getenv("EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL
            )

        if mode == "mock":
            return {
                "mode": "mock",
                "source": runtime_source,
                "base_url": base_url,
                "model": model,
                "embedding_model": embedding_model,
                "api_key": api_key,
            }

        if api_key:
            return {
                "mode": "provider",
                "source": runtime_source,
                "base_url": base_url,
                "model": model,
                "embedding_model": embedding_model,
                "api_key": api_key,
            }

        if mode == "provider":
            return {
                "mode": "fallback",
                "source": runtime_source,
                "base_url": base_url,
                "model": model,
                "embedding_model": embedding_model,
                "api_key": api_key,
            }

        return {
            "mode": "mock",
            "source": runtime_source,
            "base_url": base_url,
            "model": model,
            "embedding_model": embedding_model,
            "api_key": api_key,
        }

    def _build_default_headers(self, base_url: str, source: str) -> dict[str, str]:
        if not base_url or source != "generic":
            return {}

        parsed_base_url = urlparse(base_url)
        origin = os.getenv("LLM_HTTP_ORIGIN", "").strip()
        if not origin and parsed_base_url.scheme and parsed_base_url.netloc:
            origin = f"{parsed_base_url.scheme}://{parsed_base_url.netloc}"

        referer = os.getenv("LLM_HTTP_REFERER", "").strip()
        if not referer and origin:
            referer = f"{origin}/"

        headers = {
            "Accept": "application/json",
            "User-Agent": os.getenv("LLM_HTTP_USER_AGENT", "").strip()
            or DEFAULT_BROWSER_USER_AGENT,
        }
        if origin:
            headers["Origin"] = origin
        if referer:
            headers["Referer"] = referer
        return headers

    def _get_client(self, base_url: str, api_key: str, source: str) -> OpenAI:
        headers = self._build_default_headers(base_url, source)
        signature = (base_url, api_key, tuple(sorted(headers.items())))
        if self._client is None or self._client_signature != signature:
            client_kwargs = {"api_key": api_key}
            if base_url:
                client_kwargs["base_url"] = base_url
            if headers:
                client_kwargs["default_headers"] = headers
            self._client = OpenAI(**client_kwargs)
            self._client_signature = signature
        return self._client

    def build_mock_response(
        self,
        prompt: str,
        session: ConversationSession,
        teaching_mode: bool,
        knowledge_context: str = "",
    ) -> str:
        persona = TEACHING_PERSONAS[session.persona]
        topic = re.sub(r"\s+", " ", prompt).strip() or "这个问题"
        topic = topic[:50]
        previous_question = session.last_user_message(exclude_current=True)
        context_hint = ""

        if knowledge_context:
            context_preview = re.sub(r"\s+", " ", knowledge_context).strip()[:80]
            context_hint = (
                f"我会优先参考你上传的资料。当前最相关的教材内容大意是：{context_preview}。"
            )

        if re.search(r"(刚才|上一轮|上一个|刚刚).*(问|说)|我刚才问了什么", prompt):
            if previous_question:
                response = (
                    f"你上一轮问的是“{previous_question}”。"
                    f"如果你愿意，我可以继续沿着这个问题往下拆。"
                )
            else:
                response = (
                    "这轮新会话里还没有上一题可以回忆。"
                    "你先抛一个问题，我马上接着讲。"
                )
            if teaching_mode:
                response += "课堂模式下，我也可以把它改成板书式步骤说明。"
            if context_hint:
                response += context_hint
            return response

        if session.persona == "math":
            response = (
                f"{persona['mock_prefix']}你提到的是“{topic}”。"
                "第一步，先确认题目在问什么。第二步，抓住关键公式或数量关系。"
                "第三步，把已知条件代进去，检查结果是否合理。"
                f"{persona['mock_style']}"
            )
        elif session.persona == "english":
            response = (
                f"{persona['mock_prefix']}你现在关注的是“{topic}”。"
                "先用中文理解它的含义，再用一句英文去表达。"
                "For example, we can explain it step by step. "
                "这句话的意思是“我们可以一步一步来解释它”。"
            )
        elif session.persona == "coding":
            response = (
                f"{persona['mock_prefix']}你问的是“{topic}”。"
                "我建议先明确输入、处理过程和输出，再决定代码怎么写。"
                f"{persona['mock_style']}如果你愿意，我下一轮可以把它压成一个极短示例。"
            )
        else:
            response = (
                f"{persona['mock_prefix']}关于“{topic}”，"
                "先抓住核心概念，再联系一个学生熟悉的场景去理解。"
                f"{persona['mock_style']}如果你继续追问，我会顺着上一轮内容讲下去。"
            )

        if teaching_mode:
            response += (
                "现在是课堂模式，所以我会更强调步骤和讲解节奏。"
                "你也可以直接问我下一步怎么想。"
            )
        if context_hint:
            response += context_hint
        return response

    def create_stream(
        self,
        session: ConversationSession,
        prompt: str,
        teaching_mode: bool,
        knowledge_context: str = "",
    ) -> Iterable:
        runtime = self.resolve_runtime()
        mock_response = self.build_mock_response(
            prompt, session, teaching_mode, knowledge_context=knowledge_context
        )
        if runtime["mode"] == "mock":
            return MockStream(mock_response)

        if runtime["mode"] == "fallback":
            return MockStream(f"{FALLBACK_MESSAGE}{mock_response}")

        client = self._get_client(
            base_url=runtime["base_url"],
            api_key=runtime["api_key"],
            source=runtime["source"],
        )
        try:
            system_prompt = TEACHING_PERSONAS[session.persona]["prompt"]
            if teaching_mode:
                system_prompt = f"{system_prompt}\n\n{CLASSROOM_PROMPT}"
            request_kwargs = {
                "model": runtime["model"],
                "messages": session.build_messages(
                    system_prompt=system_prompt,
                    knowledge_context=knowledge_context,
                ),
                "temperature": _read_optional_float("LLM_TEMPERATURE", 0.6),
                "stream": True,
            }
            max_tokens = _read_optional_positive_int("LLM_MAX_TOKENS")
            if max_tokens is not None:
                request_kwargs["max_tokens"] = max_tokens
            return client.chat.completions.create(
                **request_kwargs,
            )
        except Exception as exc:
            record_runtime_warning(
                "llm.provider_fallback",
                "真实 provider 调用失败，已切回演示回答",
                source=runtime["source"],
                model=runtime["model"],
                error=str(exc),
            )
            return MockStream(f"{FALLBACK_MESSAGE}{mock_response}")

    def get_embedding(self, text: str) -> Optional[List[float]]:
        runtime = self.resolve_runtime()
        if runtime["mode"] != "provider" or not runtime["api_key"]:
            return None
        client = self._get_client(
            base_url=runtime["base_url"],
            api_key=runtime["api_key"],
            source=runtime["source"],
        )
        try:
            response = client.embeddings.create(
                model=runtime["embedding_model"],
                input=text,
            )
            return response.data[0].embedding
        except Exception:
            return None


_service = LLMService()
_registry: Optional[SessionRegistry] = None
_registry_signature: Optional[tuple[str, str, str]] = None


def _get_registry() -> SessionRegistry:
    global _registry, _registry_signature
    signature = (
        os.getenv("DB_PATH", "").strip(),
        os.getenv("DEMO_SESSION_TTL_SECONDS", "").strip(),
        os.getenv("DEMO_SESSION_MAX_COUNT", "").strip(),
    )
    if _registry is None or _registry_signature != signature:
        _registry = SessionRegistry()
        _registry_signature = signature
    return _registry


def create_session(persona: Optional[str] = None) -> ConversationSession:
    return _get_registry().create_session(persona=_normalize_persona(persona))


def reset_session(session_id: str) -> Optional[ConversationSession]:
    return _get_registry().reset_session(session_id)


def get_session(session_id: Optional[str]) -> Optional[ConversationSession]:
    return _get_registry().get_session(session_id)


def list_sessions(limit: int = 20) -> List[dict]:
    return _get_registry().list_sessions(limit=limit)


def get_session_detail(session_id: str, message_limit: int = 80) -> Optional[dict]:
    return _get_registry().get_session_detail(session_id, message_limit=message_limit)


def delete_session(session_id: str) -> bool:
    return _get_registry().delete_session(session_id)


def get_session_registry_status() -> dict:
    registry = _get_registry()
    persistence = registry.get_persistence_status()
    return {
        "session_persistence": persistence["mode"],
        "db_path": persistence["db_path"],
        "persistence_ready": persistence["ready"],
        "persistence_error": persistence["error"],
        "session_count": registry.count_sessions(),
    }


def get_runtime_status() -> dict:
    runtime = _service.resolve_runtime()
    model_name = runtime["model"]
    if runtime["mode"] != "provider" and not runtime["api_key"]:
        model_name = "demo-assistant"
    return {
        "mode": runtime["mode"],
        "source": runtime["source"],
        "model": model_name,
        "embedding_model": runtime["embedding_model"],
        "provider_configured": bool(runtime["api_key"]),
        "embedding_available": runtime["mode"] == "provider" and bool(runtime["api_key"]),
        "personas": {
            key: value["label"] for key, value in TEACHING_PERSONAS.items()
        },
    }


def get_embedding(text: str) -> Optional[List[float]]:
    return _service.get_embedding(text)


def llm_stream(
    prompt: str,
    session_id: Optional[str] = None,
    persona: Optional[str] = None,
    teaching_mode: bool = False,
    knowledge_context: str = "",
) -> tuple[Iterable, ConversationSession]:
    registry = _get_registry()
    normalized_persona = _normalize_persona(persona)
    session = registry.get_or_create_session(
        session_id=session_id,
        persona=normalized_persona,
    )
    session.add_message("user", prompt)
    record_runtime_event(
        "llm.turn_started",
        "已接收新的用户问题",
        session_id=session.session_id,
        persona=session.persona,
        prompt_preview=prompt[:80],
    )
    stream = _service.create_stream(
        session=session,
        prompt=prompt,
        teaching_mode=teaching_mode,
        knowledge_context=knowledge_context,
    )
    return stream, session
