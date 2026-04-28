from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_DEMO_ROOT = PROJECT_ROOT / "web_demo"
if str(WEB_DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO_ROOT))


def parse_stream_lines(raw_text: str) -> list[dict]:
    return [
        json.loads(line)
        for line in raw_text.splitlines()
        if line.strip()
    ]


def collect_text(events: list[dict]) -> str:
    return "".join(event.get("text", "") for event in events)


def print_step(message: str) -> None:
    print(f"[smoke] {message}")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="dh_live_smoke_") as temp_dir:
        os.environ["DEMO_LLM_MODE"] = "mock"
        os.environ["ASR_BACKEND"] = "disabled"
        os.environ["TTS_BACKEND"] = "disabled"
        os.environ["KB_PERSIST_DIR"] = temp_dir

        import server_realtime
        from voiceapi import knowledge_base as knowledge_base_module

        knowledge_base_module._kb_instance = None

        with TestClient(server_realtime.app) as client:
            print_step("checking runtime and health endpoints")
            runtime = client.get("/runtime/status")
            require(runtime.status_code == 200, f"/runtime/status failed: {runtime.status_code}")
            runtime_payload = runtime.json()
            require(runtime_payload.get("streaming_strategy") == "pipeline", "streaming strategy mismatch")

            health = client.get("/healthz")
            require(health.status_code == 200, f"/healthz failed: {health.status_code}")

            print_step("creating demo session")
            session_response = client.post("/session/new", json={"persona": "math"})
            require(session_response.status_code == 200, f"/session/new failed: {session_response.status_code}")
            session_payload = session_response.json()
            session_id = session_payload["session_id"]

            print_step("running first teaching round")
            first_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "请解释勾股定理。",
                    "session_id": session_id,
                    "persona": "math",
                    "teaching_mode": True,
                },
            )
            require(first_response.status_code == 200, f"/eb_stream failed: {first_response.status_code}")
            first_events = parse_stream_lines(first_response.text)
            require(first_events and first_events[-1].get("endpoint"), "first stream did not terminate cleanly")

            print_step("verifying memory carry-over")
            memory_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "我刚才问了什么？",
                    "session_id": session_id,
                    "persona": "math",
                },
            )
            require(memory_response.status_code == 200, "memory stream request failed")
            memory_text = collect_text(parse_stream_lines(memory_response.text))
            require("勾股定理" in memory_text, "session memory did not retain previous question")

            print_step("uploading a small teaching document")
            upload_response = client.post(
                "/kb/upload",
                files={"file": ("math.txt", "勾股定理适用于直角三角形。".encode("utf-8"), "text/plain")},
                data={"tag": "几何", "subject": "math"},
            )
            require(upload_response.status_code == 200, f"/kb/upload failed: {upload_response.status_code}")
            doc_record = upload_response.json()

            search_response = client.get("/kb/search", params={"query": "勾股定理", "top_k": 3})
            require(search_response.status_code == 200, f"/kb/search failed: {search_response.status_code}")
            search_results = search_response.json()
            require(search_results and search_results[0]["doc_id"] == doc_record["doc_id"], "knowledge search mismatch")

            print_step("resetting session and checking memory reset")
            reset_response = client.post(f"/session/{session_id}/reset")
            require(reset_response.status_code == 200, f"/session reset failed: {reset_response.status_code}")

            forgotten_response = client.post(
                "/eb_stream",
                json={
                    "input_mode": "text",
                    "prompt": "我刚才问了什么？",
                    "session_id": session_id,
                    "persona": "math",
                },
            )
            require(forgotten_response.status_code == 200, "post-reset stream request failed")
            forgotten_text = collect_text(parse_stream_lines(forgotten_response.text))
            require("还没有上一题" in forgotten_text, "session reset did not clear memory")

            print_step("cleaning uploaded knowledge document")
            delete_response = client.delete(f"/kb/{doc_record['doc_id']}")
            require(delete_response.status_code == 200, f"/kb delete failed: {delete_response.status_code}")

        knowledge_base_module._kb_instance = None

    print("[smoke] PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
