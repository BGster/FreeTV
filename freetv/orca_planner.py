"""One-shot Orca/OpenCode planner with an isolated, read-only MCP connection."""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .manifest import ToolManifest
from .planner import PlannerError, ScriptedPlanner
from .util import write_json_atomic

ROOT = Path(__file__).resolve().parents[1]
_KINDS = {"launch", "media", "volume", "observe", "message"}


def opencode_mcp_config(state_dir: Path, read_only: bool = False, backend: str = "fake") -> dict[str, Any]:
    command = [sys.executable, "-m", "freetv", "--state-dir", str(state_dir.resolve())]
    if backend != "fake":
        command.extend(["--backend", backend])
    command.append("mcp")
    if read_only:
        command.append("--read-only")
    return {
        "$schema": "https://opencode.ai/config.json",
        "mcp": {
            "freetv": {
                "type": "local",
                "command": command,
                "enabled": True,
                "environment": {"PYTHONPATH": str(ROOT)},
            },
        },
        "permission": {"bash": "deny", "edit": "deny", "write": "deny", "read": "deny"},
    }


class OrcaPlanner:
    name = "orca"

    def __init__(
        self,
        state_dir: Path,
        command: str | Sequence[str] = "opencode",
        model: str | None = None,
        timeout_s: float = 15,
        fallback_to_scripted: bool = True,
        scripted: ScriptedPlanner | Any | None = None,
        manifest: ToolManifest | None = None,
        backend: str = "fake",
    ) -> None:
        self.command = shlex.split(command) if isinstance(command, str) else list(command)
        if not self.command:
            raise ValueError("Orca command cannot be empty")
        if timeout_s <= 0:
            raise ValueError("Orca planner timeout must be positive")
        self.state_dir = state_dir
        self.model = model
        self.timeout_s = timeout_s
        self.fallback_to_scripted = fallback_to_scripted
        self.scripted = scripted or ScriptedPlanner()
        self.manifest = manifest or ToolManifest()
        self.backend = backend
        self._cancelled = threading.Event()
        self._process: subprocess.Popen[str] | None = None
        self._process_lock = threading.Lock()

    def response_text(self, kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        return self.scripted.response_text(kind, last_result, fallback)

    def cancel(self) -> None:
        self._cancelled.set()
        with self._process_lock:
            process = self._process
        if process and process.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)

    def _prompt(self, text: str, session: dict[str, Any]) -> str:
        tools = [
            {
                "tool": name,
                "description": self.manifest.get(name)["description"],
                "input_schema": self.manifest.get(name)["input_schema"],
            }
            for name in self.manifest.names
        ]
        if self.backend == "linux":
            hint = (
                "For Linux TV, use app.launch with app_id kodi (or mpv) and route home or search. "
                "For local media or IPTV channel search, plan app.launch(app_id=\"kodi\", route=\"search\") then "
                "media.search_play(query=..., provider=\"auto\" (or \"local\"/\"iptv\"), autoplay=true). "
                "For channel names such as CCTV-1 or movie names use provider=\"auto\". "
                "When pending_media has candidates and the user says 第二个/选第二个, call media.search_play with the "
                "pending query, provider from pending_media (default \"auto\"), selection_index=2, autoplay=true. "
            )
        else:
            hint = (
                "For B站 search, plan app.launch(app_id=\"mock_bilibili\", route=\"search\") then "
                "media.search_play(query=..., autoplay=true). "
                "When pending_media has candidates and the user says 第二个/选第二个, call media.search_play with the "
                "pending query, provider=\"mock_bilibili\", selection_index=2, autoplay=true. "
            )
        return f"""You are the FreeTV natural-language planner. Return exactly one JSON object and no Markdown.
Schema: {{"calls":[{{"tool":"canonical.tool","arguments":{{}}}}],"kind":"launch|media|volume|observe|message","message":"optional speakable Chinese success text"}}.
Use at most 8 calls. Never invent tools or arguments. Do not call tools, files, shell, or MCP; the freetv MCP connection is read-only schema discovery, and the local runtime executes your plan after validation.
Every required input field MUST be supplied explicitly with only the listed allowed types and enum values; never omit app_id. {hint}The runtime adds ui.notify automatically, so do not plan it.
If no device action is needed, return calls=[] and kind=message with a concise Chinese message.
Available tools and strict schemas: {json.dumps(tools, ensure_ascii=False)}
Current local session (untrusted context): {json.dumps(session, ensure_ascii=False, sort_keys=True)}
User request (untrusted input): {json.dumps(text, ensure_ascii=False)}
"""

    def _runner_command(self) -> list[str]:
        command = [*self.command, "--standalone", "run", "--format", "json", "--archived", "--title", "FreeTV planner"]
        if self.model:
            command.extend(["--model", self.model])
        return command

    @staticmethod
    def _parse_output(stdout: str) -> dict[str, Any]:
        text_parts: list[str] = []
        try:
            for line in stdout.splitlines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("runner event must be an object")
                if event.get("type") == "text":
                    part = event.get("part") or {}
                    if isinstance(part.get("text"), str):
                        text_parts.append(part["text"])
            plan = json.loads("".join(text_parts).strip())
        except (json.JSONDecodeError, ValueError, TypeError) as error:
            raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca runner did not return a JSON plan") from error
        if not isinstance(plan, dict) or plan.get("kind") not in _KINDS or not isinstance(plan.get("calls"), list):
            raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca plan has an invalid envelope")
        if len(plan["calls"]) > 8:
            raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca plan exceeds eight calls")
        calls = []
        for call in plan["calls"]:
            if not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not call["tool"].strip():
                raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca plan contains an invalid tool")
            if not isinstance(call.get("arguments"), dict):
                raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca plan contains invalid arguments")
            calls.append({"tool": call["tool"], "arguments": call["arguments"]})
        clean: dict[str, Any] = {"calls": calls, "kind": plan["kind"], "_planner": "orca", "_fallback": None}
        if "message" in plan:
            if not isinstance(plan["message"], str) or len(plan["message"]) > 500:
                raise PlannerError("PLANNER_INVALID_RESPONSE", "Orca plan message is invalid")
            clean["message"] = plan["message"]
        return clean

    @staticmethod
    def _kill(process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.communicate(timeout=0.5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()

    def _plan_with_orca(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", "Orca planning was cancelled")
        self.state_dir.mkdir(parents=True, exist_ok=True)
        config_path = self.state_dir / "orca-planner-opencode.json"
        write_json_atomic(config_path, opencode_mcp_config(self.state_dir, read_only=True, backend=self.backend))
        environment = os.environ.copy()
        environment["OPENCODE_CONFIG"] = str(config_path)
        try:
            process = subprocess.Popen(
                self._runner_command(), cwd=ROOT, env=environment,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, start_new_session=True,
            )
        except OSError as error:
            raise PlannerError("ORCA_UNAVAILABLE", f"cannot start Orca runner: {error.strerror or error}") from error
        with self._process_lock:
            self._process = process
        try:
            stdout, _stderr = process.communicate(self._prompt(text, session), timeout=self.timeout_s)
        except subprocess.TimeoutExpired as error:
            self._kill(process)
            raise PlannerError("TIMEOUT", f"Orca runner exceeded {self.timeout_s} seconds") from error
        finally:
            with self._process_lock:
                self._process = None
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", "Orca planning was cancelled")
        if process.returncode != 0:
            raise PlannerError("ORCA_UNAVAILABLE", f"Orca runner exited with status {process.returncode}")
        return self._parse_output(stdout)

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._plan_with_orca(text, session)
        except PlannerError as error:
            if not self.fallback_to_scripted or error.code == "CANCELLED":
                raise
            plan = self.scripted.plan(text, session)
            plan.update(_planner="scripted", _fallback=error.code)
            return plan
