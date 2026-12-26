"""Thin Stage 0 gateway: validation, risk enforcement, execution, and audit."""

from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .confirmations import ConfirmationError, ConfirmationStore
from .errors import user_message_for_error
from .manifest import SchemaError, ToolManifest
from .transport import DeviceTransport, TransportError
from .util import new_id, read_json, utc_iso, write_json_atomic

_DENIED_TOOLS = {"debug.shell": "R4", "system.root": "R4", "debug.input_injection": "R4", "app.install": "R3"}


class ToolGateway:
    def __init__(
        self,
        transport: DeviceTransport,
        state_dir: Path,
        audit: AuditLog | None = None,
        manifest: ToolManifest | None = None,
        confirmations: ConfirmationStore | None = None,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self.transport = transport
        self.manifest = manifest or ToolManifest()
        self.audit = audit or AuditLog(state_dir / "audit.jsonl")
        self.confirmations = confirmations or ConfirmationStore(state_dir / "confirmations.json")
        self.receipts_path = state_dir / "receipts.json"
        self.executor = executor or ThreadPoolExecutor(max_workers=4, thread_name_prefix="stage0-tool")
        self._owns_executor = executor is None

    def close(self) -> None:
        if self._owns_executor:
            self.executor.shutdown(wait=False, cancel_futures=False)

    def _audit_fields(
        self, tool: str | None, version: str | None, risk: str | None, arguments: dict[str, Any],
        session_id: str, trace_id: str, actor: str,
    ) -> dict[str, Any]:
        return {
            "tool": tool, "version": version, "risk": risk, "args_redacted": arguments,
            "session_id": session_id, "trace_id": trace_id, "actor": actor, "backend": self.transport.backend,
        }

    def _result(
        self, ok: bool, tool: str, call_id: str, session_id: str, trace_id: str, started: float,
        output: dict[str, Any] | None = None, error_code: str | None = None, message: str | None = None,
        details: dict[str, Any] | None = None, risk: str | None = None, version: str | None = None,
        source: str = "text", deduplicated: bool = False,
    ) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "backend": self.transport.backend, "risk": risk, "version": version,
            "latency_ms": round((time.monotonic() - started) * 1000, 3), "source": source,
        }
        if deduplicated:
            meta["deduplicated"] = True
        result: dict[str, Any] = {
            "ok": ok, "tool": tool, "call_id": call_id, "session_id": session_id,
            "trace_id": trace_id, "result": output, "meta": meta,
        }
        if error_code:
            error_payload: dict[str, Any] = {
                "code": error_code,
                "message": message or error_code,
                "user_message": user_message_for_error(error_code),
            }
            if details is not None:
                error_payload["details"] = details
            result["error"] = error_payload
        return result

    def _receipt(self, call_id: str) -> dict[str, Any] | None:
        result = read_json(self.receipts_path, {}).get(call_id)
        return copy.deepcopy(result) if result else None

    def _save_receipt(self, call_id: str, result: dict[str, Any]) -> None:
        receipts = read_json(self.receipts_path, {})
        receipts[call_id] = result
        write_json_atomic(self.receipts_path, receipts)

    def _execute(self, tool: str, arguments: dict[str, Any], call_id: str) -> dict[str, Any]:
        if tool == "app.launch":
            return self.transport.launch(arguments["app_id"], arguments["route"])
        if tool == "media.search_play":
            return self.transport.search_play(
                arguments["query"], arguments["provider"], arguments.get("selection_index"), arguments["autoplay"]
            )
        if tool == "device.set_volume":
            return self.transport.set_volume(arguments["volume"], arguments["stream"])
        if tool == "ui.notify":
            return self.transport.notify(
                arguments["text"], arguments["speak"], arguments["kind"], arguments["duration_ms"], call_id
            )
        if tool == "screen.observe":
            return self.transport.observe(arguments["detail"], arguments["max_nodes"])
        raise TransportError("unregistered tool", "POLICY_BLOCKED")

    def call(
        self,
        tool: str,
        arguments: dict[str, Any] | None = None,
        *,
        call_id: str | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
        actor: str = "local-user",
        source: str = "text",
        cancel_event: threading.Event | None = None,
        planner_read_only: bool = False,
    ) -> dict[str, Any]:
        started = time.monotonic()
        raw_arguments = arguments or {}
        call_id = call_id or new_id("call")
        session_id = session_id or new_id("session")
        trace_id = trace_id or new_id("trace")
        receipt = None if planner_read_only else self._receipt(call_id)
        if receipt and receipt.get("ok"):
            receipt.update(call_id=call_id, session_id=session_id, trace_id=trace_id)
            receipt["meta"]["deduplicated"] = True
            receipt["meta"]["latency_ms"] = round((time.monotonic() - started) * 1000, 3)
            self.audit.record(
                "tool.result", decision="dedup", result_status="ok",
                **self._audit_fields(tool, receipt["meta"].get("version"), receipt["meta"].get("risk"), raw_arguments, session_id, trace_id, actor),
            )
            return receipt

        if tool not in self.manifest.names:
            risk = _DENIED_TOOLS.get(tool, "R3")
            fields = self._audit_fields(tool, None, risk, raw_arguments, session_id, trace_id, actor)
            self.audit.record("policy.block", decision=f"deny:{risk.lower()}", result_status="blocked", error_code="POLICY_BLOCKED", **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code="POLICY_BLOCKED", message="tool is not registered in the Stage 0 static manifest", risk=risk, source=source)

        definition = self.manifest.get(tool)
        version = definition["version"]
        try:
            clean = self.manifest.arguments(tool, raw_arguments)
        except SchemaError as error:
            fields = self._audit_fields(tool, version, definition["risk"], raw_arguments, session_id, trace_id, actor)
            self.audit.record("tool.result", decision="deny:schema", result_status="invalid", error_code="INVALID_ARGUMENT", **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code="INVALID_ARGUMENT", message=str(error), risk=definition["risk"], version=version, source=source)

        risk = "R2" if tool == "device.set_volume" and clean["volume"] > 80 else definition["risk"]
        fields = self._audit_fields(tool, version, risk, clean, session_id, trace_id, actor)
        if planner_read_only:
            self.audit.record(
                "policy.block", decision="deny:planner_read_only", result_status="blocked",
                error_code="POLICY_BLOCKED", **fields,
            )
            return self._result(
                False, tool, call_id, session_id, trace_id, started,
                error_code="POLICY_BLOCKED", message="planner MCP connection is schema-only",
                risk=risk, version=version, source=source,
            )
        if cancel_event and cancel_event.is_set():
            self.audit.record("tool.result", decision="cancel", result_status="cancelled", error_code="CANCELLED", **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code="CANCELLED", message="cancelled before execution", risk=risk, version=version, source=source)

        if risk == "R2":
            try:
                confirm_id = self.confirmations.consume(tool, clean)
            except ConfirmationError as error:
                if error.code == "CONFIRM_REQUIRED":
                    pending = self.confirmations.require(tool, clean)
                    details = {
                        "confirm_id": pending["confirm_id"], "expires_at": pending["expires_at"],
                        "summary": {"tool": tool, "arguments": clean},
                    }
                    code = "CONFIRM_REQUIRED"
                    self.audit.record("policy.confirm", decision="require", result_status="confirmation_required", error_code=code, **fields)
                else:
                    details = None
                    code = error.code
                    self.audit.record("policy.confirm", decision="deny", result_status="denied", error_code=code, **fields)
                return self._result(False, tool, call_id, session_id, trace_id, started, error_code=code, message=str(error), details=details, risk=risk, version=version, source=source)
            decision = "allow:r2:confirmed"
        else:
            decision = f"allow:{risk.lower()}"

        self.audit.record("policy.allow", decision=decision, result_status="pending", **fields)
        timeout_ms = definition["timeout_ms"]
        future = self.executor.submit(self._execute, tool, clean, call_id)
        try:
            output = future.result(timeout=timeout_ms / 1000)
            output = self.manifest.output(tool, output)
        except FutureTimeout:
            future.cancel()
            self.audit.record("tool.result", decision="timeout", result_status="timeout", error_code="TIMEOUT", latency_ms=timeout_ms, **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code="TIMEOUT", message=f"tool exceeded {timeout_ms}ms; no automatic retry", risk=risk, version=version, source=source)
        except TransportError as error:
            self.audit.record("tool.result", decision="error", result_status="error", error_code=error.code, **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code=error.code, message=str(error), risk=risk, version=version, source=source)
        except Exception as error:
            self.audit.record("tool.result", decision="error", result_status="error", error_code="INTERNAL", **fields)
            return self._result(False, tool, call_id, session_id, trace_id, started, error_code="INTERNAL", message=str(error), risk=risk, version=version, source=source)

        result = self._result(True, tool, call_id, session_id, trace_id, started, output=output, risk=risk, version=version, source=source)
        self._save_receipt(call_id, result)
        self.audit.record("tool.result", decision="allow", result_status="ok", **fields)
        if tool == "ui.notify" and clean["speak"]:
            tts = output.get("tts") or {}
            self.audit.record(
                "feedback.tts", decision="fallback" if not output.get("spoke") else "allow", result_status="ok",
                args_redacted={
                    "sink": output["sink"], "spoke": output["spoke"],
                    "backend": tts.get("backend", "none"), "artifact": tts.get("artifact", ""),
                    "bytes": tts.get("bytes", 0), "played": bool(tts.get("played", False)),
                }, **{
                    key: value for key, value in fields.items() if key != "args_redacted"
                },
            )
        return result
