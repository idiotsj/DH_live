from __future__ import annotations

import json
import logging
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Optional


DEFAULT_RUNTIME_LOG_DIR = "./runtime_logs"
DEFAULT_ERROR_BUFFER_SIZE = 12
DEFAULT_METRIC_WINDOW = 50


def _read_positive_int(env_name: str, default: int) -> int:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return default
    try:
        value = int(raw_value)
    except ValueError:
        return default
    return value if value > 0 else default


def _safe_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _average_metric(items: deque[dict], key: str) -> Optional[float]:
    values = [item[key] for item in items if item.get(key) is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 1)


@dataclass
class TurnTelemetry:
    turn_id: str
    session_id: str
    persona: str
    input_mode: str
    started_at: float = field(default_factory=time.time)
    llm_first_chunk_at: Optional[float] = None
    tts_first_audio_at: Optional[float] = None


class TrialRuntimeState:
    def __init__(self) -> None:
        self._lock = Lock()
        self._logger = logging.getLogger("dh_live.realtime")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._initialized = False
        self.log_dir = str(Path(DEFAULT_RUNTIME_LOG_DIR).resolve())
        self.log_path = ""
        self.error_buffer_size = DEFAULT_ERROR_BUFFER_SIZE
        self.metric_window = DEFAULT_METRIC_WINDOW
        self._recent_errors: deque[str] = deque(maxlen=self.error_buffer_size)
        self._metric_history: deque[dict] = deque(maxlen=self.metric_window)
        self._last_latency = {
            "llm_first_chunk_ms": None,
            "tts_first_audio_ms": None,
            "turn_total_ms": None,
        }
        self._active_turns: dict[str, TurnTelemetry] = {}

    def initialize(self) -> None:
        with self._lock:
            self.log_dir = str(
                Path(os.getenv("RUNTIME_LOG_DIR", DEFAULT_RUNTIME_LOG_DIR)).expanduser().resolve()
            )
            Path(self.log_dir).mkdir(parents=True, exist_ok=True)
            self.log_path = str((Path(self.log_dir) / "realtime-runtime.log").resolve())
            self.error_buffer_size = _read_positive_int(
                "RUNTIME_ERROR_BUFFER_SIZE",
                DEFAULT_ERROR_BUFFER_SIZE,
            )
            self.metric_window = _read_positive_int(
                "RUNTIME_METRIC_WINDOW",
                DEFAULT_METRIC_WINDOW,
            )
            self._recent_errors = deque(self._recent_errors, maxlen=self.error_buffer_size)
            self._metric_history = deque(self._metric_history, maxlen=self.metric_window)

            for handler in list(self._logger.handlers):
                if isinstance(handler, TimedRotatingFileHandler):
                    self._logger.removeHandler(handler)
                    handler.close()

            file_handler = TimedRotatingFileHandler(
                self.log_path,
                when="midnight",
                backupCount=14,
                encoding="utf-8",
            )
            file_handler.setFormatter(
                logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
            )
            self._logger.addHandler(file_handler)
            self._initialized = True

    def shutdown(self) -> None:
        with self._lock:
            for handler in list(self._logger.handlers):
                self._logger.removeHandler(handler)
                try:
                    handler.flush()
                except Exception:
                    pass
                try:
                    handler.close()
                except Exception:
                    pass
            self._initialized = False

    def _emit(self, level: int, event: str, message: str, **data) -> None:
        payload = {"event": event, "message": message, **data}
        try:
            self._logger.log(level, _safe_json(payload))
        except Exception:
            return

    def record_event(self, event: str, message: str, **data) -> None:
        self._emit(logging.INFO, event, message, **data)

    def record_warning(self, event: str, message: str, **data) -> None:
        self._emit(logging.WARNING, event, message, **data)

    def record_error(self, event: str, message: str, **data) -> None:
        timestamp = time.strftime("%H:%M:%S", time.localtime())
        summary = f"{timestamp} {message}"
        with self._lock:
            self._recent_errors.appendleft(summary)
        self._emit(logging.ERROR, event, message, **data)

    def begin_turn(self, session_id: str, persona: str, input_mode: str) -> str:
        turn_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._active_turns[turn_id] = TurnTelemetry(
                turn_id=turn_id,
                session_id=session_id,
                persona=persona,
                input_mode=input_mode,
            )
        return turn_id

    def mark_llm_first_chunk(self, turn_id: Optional[str]) -> None:
        if not turn_id:
            return
        with self._lock:
            turn = self._active_turns.get(turn_id)
            if turn and turn.llm_first_chunk_at is None:
                turn.llm_first_chunk_at = time.time()

    def mark_tts_first_audio(self, turn_id: Optional[str]) -> None:
        if not turn_id:
            return
        with self._lock:
            turn = self._active_turns.get(turn_id)
            if turn and turn.tts_first_audio_at is None:
                turn.tts_first_audio_at = time.time()

    def end_turn(self, turn_id: Optional[str], status: str = "completed") -> dict:
        if not turn_id:
            return self.get_latency_snapshot()

        with self._lock:
            turn = self._active_turns.pop(turn_id, None)
            if turn is None:
                return self.get_latency_snapshot()

            completed_at = time.time()
            metrics = {
                "llm_first_chunk_ms": (
                    round((turn.llm_first_chunk_at - turn.started_at) * 1000, 1)
                    if turn.llm_first_chunk_at is not None
                    else None
                ),
                "tts_first_audio_ms": (
                    round((turn.tts_first_audio_at - turn.started_at) * 1000, 1)
                    if turn.tts_first_audio_at is not None
                    else None
                ),
                "turn_total_ms": round((completed_at - turn.started_at) * 1000, 1),
            }
            self._last_latency = metrics
            self._metric_history.append(metrics)

        self.record_event(
            "turn.completed",
            "单轮对话已完成",
            turn_id=turn.turn_id,
            session_id=turn.session_id,
            persona=turn.persona,
            input_mode=turn.input_mode,
            status=status,
            latency=metrics,
        )
        return self.get_latency_snapshot()

    def get_latency_snapshot(self) -> dict:
        with self._lock:
            return {
                **self._last_latency,
                "average_llm_first_chunk_ms": _average_metric(
                    self._metric_history,
                    "llm_first_chunk_ms",
                ),
                "average_tts_first_audio_ms": _average_metric(
                    self._metric_history,
                    "tts_first_audio_ms",
                ),
                "average_turn_total_ms": _average_metric(
                    self._metric_history,
                    "turn_total_ms",
                ),
            }

    def get_snapshot(self) -> dict:
        with self._lock:
            last_errors = list(self._recent_errors)
        return {
            "log_path": self.log_path,
            "log_dir": self.log_dir,
            "last_errors": last_errors,
            "latency": self.get_latency_snapshot(),
        }


_runtime_state = TrialRuntimeState()


def initialize_runtime_state() -> None:
    _runtime_state.initialize()


def shutdown_runtime_state() -> None:
    _runtime_state.shutdown()


def begin_runtime_turn(session_id: str, persona: str, input_mode: str) -> str:
    return _runtime_state.begin_turn(session_id=session_id, persona=persona, input_mode=input_mode)


def mark_runtime_llm_first_chunk(turn_id: Optional[str]) -> None:
    _runtime_state.mark_llm_first_chunk(turn_id)


def mark_runtime_tts_first_audio(turn_id: Optional[str]) -> None:
    _runtime_state.mark_tts_first_audio(turn_id)


def end_runtime_turn(turn_id: Optional[str], status: str = "completed") -> dict:
    return _runtime_state.end_turn(turn_id=turn_id, status=status)


def record_runtime_event(event: str, message: str, **data) -> None:
    _runtime_state.record_event(event, message, **data)


def record_runtime_warning(event: str, message: str, **data) -> None:
    _runtime_state.record_warning(event, message, **data)


def record_runtime_error(event: str, message: str, **data) -> None:
    _runtime_state.record_error(event, message, **data)


def get_runtime_state_snapshot() -> dict:
    return _runtime_state.get_snapshot()
