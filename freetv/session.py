"""Short-lived Stage 0 session with explicit whitelist-only local state."""

from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from .errors import user_message_for_error
from .gateway import ToolGateway
from .planner import PlannerError, ScriptedPlanner
from .util import new_id, read_json, write_json_atomic

PLANNER_TIMEOUT_SECONDS = 15


class SessionStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def get(self, session_id: str) -> dict[str, Any]:
        return read_json(self.path, {}).get(session_id, {"state": "idle", "last_app": None, "provider": None, "pending_media": None})

    def save(self, session_id: str, value: dict[str, Any]) -> None:
        sessions = read_json(self.path, {})
        sessions[session_id] = value
        write_json_atomic(self.path, sessions)


class Stage0Session:
    def __init__(
        self,
        gateway: ToolGateway,
        state_dir: Path,
        planner: Any | None = None,
        planner_timeout_s: float = PLANNER_TIMEOUT_SECONDS,
    ) -> None:
        self.gateway = gateway
        self.planner = planner or ScriptedPlanner()
        self.planner_timeout_s = planner_timeout_s
        self.store = SessionStore(state_dir / "sessions.json")
        self.cancel_event = threading.Event()
        self._planner_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage0-planner")

    def close(self) -> None:
        self._planner_executor.shutdown(wait=False, cancel_futures=False)

    def cancel(self) -> None:
        self.cancel_event.set()
        cancel = getattr(self.planner, "cancel", None)
        if cancel:
            cancel()

    def _notify(self, text: str, context: dict[str, str], results: list[dict[str, Any]]) -> bool:
        call = {"tool": "ui.notify", "arguments": {"text": text, "speak": True, "kind": "card", "duration_ms": 4000}}
        self.gateway.audit.record("planner.tool_calls", decision="plan", args_redacted={"calls": [call]}, **context)
        result = self.gateway.call(
            "ui.notify", call["arguments"],
            session_id=context["session_id"], trace_id=context["trace_id"], actor=context["actor"],
            cancel_event=self.cancel_event,
        )
        results.append(result)
        return result["ok"]

    def run(
        self,
        text: str,
        *,
        session_id: str | None = None,
        source: str = "text",
        actor: str = "local-user",
    ) -> dict[str, Any]:
        started = time.monotonic()
        session_id = session_id or new_id("session")
        trace_id = new_id("trace")
        context = {"session_id": session_id, "trace_id": trace_id, "actor": actor}
        audit_context = {**context, "backend": self.gateway.transport.backend}
        session = self.store.get(session_id)
        self.gateway.audit.record("input.received", args_redacted={"text_length": len(text), "source": source}, **audit_context)
        self.gateway.audit.record("session.created", decision="create", args_redacted={"source": source}, **audit_context)
        session["state"] = "planning"
        self.store.save(session_id, session)

        future = self._planner_executor.submit(self.planner.plan, text, copy.deepcopy(session))
        requested_planner = getattr(self.planner, "name", "scripted")
        try:
            plan = future.result(timeout=self.planner_timeout_s)
        except FutureTimeout:
            future.cancel()
            session.update(state="idle", last_error="TIMEOUT")
            self.store.save(session_id, session)
            self.gateway.audit.record("planner.timeout", decision="timeout", result_status="timeout", error_code="TIMEOUT", **audit_context)
            self.gateway.audit.record("session.idle", decision="timeout", result_status="timeout", error_code="TIMEOUT", **audit_context)
            return {
                "ok": False, "error": {"code": "TIMEOUT", "message": "planner exceeded timeout", "user_message": user_message_for_error("TIMEOUT")},
                "response": user_message_for_error("TIMEOUT"), "session_id": session_id, "trace_id": trace_id,
                "state": "idle", "results": [],
                "planner": {"requested": requested_planner, "used": None, "fallback_reason": None},
            }
        except PlannerError as error:
            session.update(state="idle", last_error=error.code)
            self.store.save(session_id, session)
            self.gateway.audit.record("planner.error", decision="error", result_status="error", error_code=error.code, **audit_context)
            self.gateway.audit.record("session.idle", decision="error", result_status="error", error_code=error.code, **audit_context)
            return {
                "ok": False, "error": {"code": error.code, "message": str(error), "user_message": error.user_message},
                "response": error.user_message, "session_id": session_id, "trace_id": trace_id,
                "state": "idle", "results": [],
                "planner": {"requested": requested_planner, "used": None, "fallback_reason": None},
            }
        except Exception as error:
            session.update(state="idle", last_error="INTERNAL")
            self.store.save(session_id, session)
            self.gateway.audit.record("planner.tool_calls", decision="error", result_status="error", error_code="INTERNAL", **audit_context)
            self.gateway.audit.record("session.idle", decision="error", result_status="error", error_code="INTERNAL", **audit_context)
            message = user_message_for_error("INTERNAL")
            return {
                "ok": False, "error": {"code": "INTERNAL", "message": str(error), "user_message": message},
                "response": message, "session_id": session_id, "trace_id": trace_id,
                "state": "idle", "results": [],
                "planner": {"requested": requested_planner, "used": None, "fallback_reason": None},
            }

        calls = plan["calls"]
        used_planner = plan.get("_planner", requested_planner)
        fallback = plan.get("_fallback")
        planner_info = {
            "requested": requested_planner, "used": used_planner, "fallback_reason": fallback,
        }
        stack_info = {
            "effective_chain": plan.get("_effective_chain"),
            "model_source": plan.get("_model_source"),
            "degrade_reason": plan.get("_degrade_reason"),
            "stack_trace": plan.get("_stack_trace"),
        }
        if any(value is not None for value in stack_info.values()):
            planner_info.update(stack_info)
        if fallback:
            self.gateway.audit.record(
                "planner.fallback", decision="fallback:scripted", result_status="ok",
                error_code=fallback, **audit_context,
            )
        self.gateway.audit.record("planner.tool_calls", decision="plan", args_redacted={"calls": calls}, **audit_context)
        results: list[dict[str, Any]] = []
        stopped = False
        for call in calls:
            if self.cancel_event.is_set():
                stopped = True
                break
            result = self.gateway.call(
                call["tool"], call["arguments"],
                session_id=context["session_id"], trace_id=context["trace_id"], actor=context["actor"],
                source=source, cancel_event=self.cancel_event,
            )
            results.append(result)
            if not result["ok"]:
                stopped = True
                break
            if call["tool"] == "app.launch":
                session["last_app"] = call["arguments"]["app_id"]
            if self.cancel_event.is_set():
                stopped = True
                break

        last_media = next((result for result in reversed(results) if result["tool"] == "media.search_play"), None)
        response_result = last_media or next((result for result in reversed(results) if result["tool"] != "ui.notify"), None)
        response_kind = "media" if last_media and last_media["ok"] else plan["kind"]
        if not stopped:
            if last_media and last_media["ok"]:
                output = last_media["result"]
                session["provider"] = output["provider"]
                last_media_call = next(call for call in reversed(calls) if call["tool"] == "media.search_play")
                session["pending_media"] = (
                    {
                        "query": last_media_call["arguments"]["query"],
                        "provider": last_media_call["arguments"].get("provider", "auto"),
                        "candidates": output["candidates"],
                    }
                    if output["status"] == "candidates_required" else None
                )
            message = self.planner.response_text(response_kind, response_result, plan.get("message"))
            if not self._notify(message, context, results):
                stopped = True

        if self.cancel_event.is_set():
            self.gateway.audit.record("session.cancelled", decision="cancel", result_status="cancelled", error_code="CANCELLED", **audit_context)
            session["last_error"] = "CANCELLED"
        elif stopped:
            error = results[-1]["error"]["code"] if results else "INTERNAL"
            session["last_error"] = error
            self.gateway.audit.record("session.stopped", decision="stop", result_status="error", error_code=error, **audit_context)
        else:
            session["last_error"] = None
        session["state"] = "idle"
        self.store.save(session_id, session)
        ok = not stopped and bool(results) and all(result["ok"] for result in results)
        if self.cancel_event.is_set():
            response = user_message_for_error("CANCELLED")
        elif stopped:
            response = user_message_for_error(results[-1]["error"]["code"] if results else "INTERNAL")
        else:
            response = self.planner.response_text(response_kind, response_result, plan.get("message"))
        self.gateway.audit.record("session.idle", decision="stop", result_status="ok" if ok else "error", error_code=session.get("last_error"), latency_ms=round((time.monotonic() - started) * 1000, 3), **audit_context)
        return {
            "ok": ok, "session_id": session_id, "trace_id": trace_id, "state": "idle",
            "response": response, "planner": planner_info,
            "results": results, "latency_ms": round((time.monotonic() - started) * 1000, 3),
        }
