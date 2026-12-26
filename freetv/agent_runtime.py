"""Unified, switchable agent runtime backends for FreeTV planners."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .agent_stack import (
    ARCHITECTURE,
    MagpieLayer,
    OrcaWrapperLayer,
    PiRuntimeLayer,
    build_stack_trace,
    inspect_stack,
    parse_pi_output,
    probe_agent_stack,
    resolve_stack,
)
from .manifest import ToolManifest
from .orca_planner import ROOT, OrcaPlanner
from .planner import PlannerError, ScriptedPlanner
from .util import read_json, utc_iso, write_json_atomic

BACKENDS = ("rules", "orca", "pi", "magpie")
CONFIG_BACKENDS = ("stack", "auto", *BACKENDS)
AUTO_PRIORITY = ("orca", "pi", "magpie")
DEFAULT_CONFIG_BACKEND = "stack"
_KINDS = {"launch", "media", "volume", "observe", "message"}
_UNSET = object()


def _which(name: str) -> str | None:
    try:
        return shutil.which(name)
    except TypeError:
        return shutil.which(name, path=os.environ.get("PATH"))


def _executable_path(argv0: str, env: dict[str, str]) -> str | None:
    if not argv0:
        return None
    if os.path.sep in argv0:
        path = Path(os.path.expanduser(argv0))
        if not path.exists() or not path.is_file() or not os.access(path, os.X_OK):
            return None
        return str(path)
    return _which(argv0)


def _split_command(raw: str | None, default: str) -> tuple[list[str], bool]:
    explicit = bool(raw and raw.strip())
    value = raw.strip() if raw is not None and raw.strip() else default
    try:
        argv = shlex.split(value)
    except ValueError:
        argv = [value]
    return (argv or [default]), explicit


def _merged_env(env: dict[str, str] | None) -> dict[str, str]:
    merged = os.environ.copy()
    if env:
        merged.update({key: value for key, value in env.items() if isinstance(value, str)})
    return merged


def _version(argv: list[str], path: str, env: dict[str, str], timeout: float) -> str:
    command = [path, *argv[1:], "--version"] if len(argv) > 1 else [path, "--version"]
    try:
        process = subprocess.run(
            command, capture_output=True, text=True, timeout=max(0.2, min(timeout, 2.0)),
            check=False, env=_merged_env(env),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [line.strip() for line in (process.stdout or "").splitlines() if line.strip()]
    return (lines[0] if lines else "")[:120]


def _probe(name: str, *, installed: bool, available: bool, path: str = "", version: str = "",
           detail: str = "", install_hint: str = "", configured: bool = False,
           **extra: Any) -> dict[str, Any]:
    return {
        "name": name, "installed": installed, "available": available,
        "path": path, "version": version, "detail": detail,
        "install_hint": install_hint, "configured": configured, **extra,
    }


def _home(env: dict[str, str]) -> Path:
    return Path(env.get("HOME") or str(Path.home()))


def probe_orca(env: dict[str, str] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    environment = _merged_env(env)
    argv, _ = _split_command(environment.get("FREETV_ORCA_COMMAND"), "opencode")
    runner = _executable_path(argv[0], environment)
    cli_argv, _ = _split_command(environment.get("FREETV_ORCA_CLI"), "orca")
    cli_path = _executable_path(cli_argv[0], environment)
    version = _version(argv, runner, environment, timeout) if runner else (
        _version(cli_argv, cli_path, environment, timeout) if cli_path else ""
    )
    hint = "Install Orca (https://orca.dev) or OpenCode, put `opencode` on PATH, or set FREETV_ORCA_COMMAND."
    if runner:
        detail = f"runner {argv[0]} at {runner}"
        if cli_path and cli_path != runner:
            detail += f"; orca CLI at {cli_path}"
        return _probe("orca", installed=True, available=True, path=runner, version=version,
                      detail=detail, install_hint=hint, configured=True, runner=argv[0], cli=cli_path or "")
    if cli_path:
        return _probe(
            "orca", installed=True, available=False, path=cli_path, version=version, configured=False,
            detail="orca CLI found, but the OpenCode runner is missing; set FREETV_ORCA_COMMAND",
            install_hint=hint, runner=argv[0], cli=cli_path,
        )
    return _probe(
        "orca", installed=False, available=False, version="", configured=False,
        detail="orca/opencode runner not found on PATH",
        install_hint=hint, runner=argv[0], cli=cli_path or "",
    )


def _pi_paths(env: dict[str, str]) -> tuple[list[str], bool, str | None]:
    argv, explicit = _split_command(env.get("FREETV_PI_COMMAND"), "pi")
    if explicit:
        return argv, True, _executable_path(argv[0], env)
    path = _which(argv[0])
    if path:
        return argv, False, path
    candidate = _home(env) / ".pi" / "agent" / "bin" / "pi"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return [str(candidate)], False, str(candidate)
    return argv, False, None


def _has_pi_credentials(env: dict[str, str]) -> bool:
    source = env.get("FREETV_PI_SOURCE_AGENT_DIR") or env.get("PI_CODING_AGENT_DIR")
    agent_dir = Path(source) if source else _home(env) / ".pi" / "agent"
    auth = agent_dir / "auth.json"
    try:
        if auth.is_file() and auth.stat().st_size > 4:
            data = json.loads(auth.read_text(encoding="utf-8"))
            return bool(isinstance(data, dict) and data)
    except (OSError, ValueError):
        return False
    return False


def probe_pi(env: dict[str, str] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    environment = _merged_env(env)
    argv, explicit, path = _pi_paths(environment)
    model = environment.get("FREETV_PI_MODEL", "").strip()
    api_key = environment.get("FREETV_PI_API_KEY", "").strip()
    has_auth = _has_pi_credentials(environment)
    version = _version(argv, path, environment, timeout) if path else ""
    hint = (
        "Install Pi Agent (curl -fsSL https://pi.dev/install.sh | sh, or npm i -g "
        "@earendil-works/pi-coding-agent) with Node >= 22.19, then configure auth and FREETV_PI_MODEL."
    )
    configured = bool(model or api_key or has_auth)
    if not path:
        return _probe("pi", installed=False, available=False, version="", configured=configured,
                      detail="pi executable not found on PATH or ~/.pi/agent/bin/pi",
                      install_hint=hint, command=argv[0], model=model)
    if not configured:
        return _probe(
            "pi", installed=True, available=False, path=path, version=version, configured=False,
            detail="pi installed but no model/credentials configured (set FREETV_PI_MODEL and pi auth)",
            install_hint=hint, command=argv[0], model=model,
        )
    return _probe(
        "pi", installed=True, available=True, path=path, version=version, configured=True,
        detail=f"pi CLI at {path}" + (f" (model {model})" if model else " (credentials configured)"),
        install_hint=hint, command=argv[0], model=model,
    )


def _magpie_command(env: dict[str, str]) -> tuple[list[str], tuple[str, str | None]]:
    argv, explicit = _split_command(env.get("FREETV_MAGPIE_COMMAND"), "magpie")
    if explicit:
        return argv, (argv[0], _executable_path(argv[0], env))
    path = _which(argv[0])
    if path:
        return argv, (argv[0], path)
    candidate = _home(env) / ".local" / "bin" / "magpie"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return [str(candidate)], (str(candidate), str(candidate))
    return argv, (argv[0], None)


def _gateway_base(gateway: str) -> str:
    base = gateway.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if not base.endswith("/v1"):
        base += "/v1"
    return base


def _http_request(url: str, *, method: str = "GET", body: bytes | None = None,
                  headers: dict[str, str] | None = None, timeout: float = 2.0) -> tuple[int, str]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"unsupported URL: {url}")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(parts.hostname, port, timeout=timeout)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        raw = response.read().decode("utf-8", "replace")
        return response.status, raw
    finally:
        connection.close()


def _validate_http_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"unsupported gateway URL: {url}")
    return url


def _gateway_health(gateway: str, key: str, timeout: float) -> tuple[bool, str]:
    base = _gateway_base(gateway)
    validate_url = _validate_http_url(base + "/models")
    origin = base[:-3] if base.endswith("/v1") else base
    candidates = [validate_url, _validate_http_url(origin.rstrip("/") + "/health")]
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    reasons: list[str] = []
    for url in candidates:
        try:
            status, _body = _http_request(url, headers=headers, timeout=max(0.2, timeout))
        except (OSError, ValueError, http.client.HTTPException) as error:
            reasons.append(f"{url}: {error}")
            continue
        if status in (401, 403):
            return False, f"gateway rejected credentials (HTTP {status})"
        if status < 500:
            return True, f"gateway reachable (HTTP {status})"
        reasons.append(f"{url}: HTTP {status}")
    return False, f"gateway unreachable: {'; '.join(reasons) if reasons else gateway}"


def probe_magpie(env: dict[str, str] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    environment = _merged_env(env)
    argv, (command_name, path) = _magpie_command(environment)
    gateway = (environment.get("FREETV_MAGPIE_GATEWAY") or environment.get("MAGPIE_GATEWAY")
               or environment.get("MAGPIE_ADDR") or "").strip()
    model = (environment.get("FREETV_MAGPIE_MODEL") or environment.get("MAGPIE_MODEL") or "").strip()
    key = (environment.get("FREETV_MAGPIE_KEY") or environment.get("MAGPIE_GATEWAY_KEY") or "").strip()
    version = _version(argv, path, environment, timeout) if path else ""
    hint = (
        "Install Magpie (curl -fsSL https://usemagpie.ai/install.sh | sh -s -- --tui), run `magpie serve`, "
        "add a provider, then set FREETV_MAGPIE_MODEL and FREETV_MAGPIE_GATEWAY/MAGPIE_GATEWAY_KEY."
    )
    if not path:
        return _probe("magpie", installed=False, available=False, version="", configured=False,
                      detail="magpie executable not found on PATH or ~/.local/bin/magpie",
                      install_hint=hint, command=command_name, model=model, gateway=gateway)
    if not model:
        return _probe(
            "magpie", installed=True, available=False, path=path, version=version, configured=False,
            detail="magpie installed; set FREETV_MAGPIE_MODEL and start the local Magpie gateway",
            install_hint=hint, command=command_name, model=model, gateway=gateway,
        )
    effective_gateway = gateway or "http://127.0.0.1:3425/v1"
    reachable, reason = _gateway_health(effective_gateway, key, timeout)
    if not reachable:
        return _probe(
            "magpie", installed=True, available=False, path=path, version=version, configured=True,
            detail=f"magpie installed; {reason} ({effective_gateway})",
            install_hint=hint, command=command_name, model=model, gateway=effective_gateway,
        )
    return _probe(
        "magpie", installed=True, available=True, path=path, version=version, configured=True,
        detail=f"magpie CLI at {path}; {reason} ({effective_gateway}, model {model})",
        install_hint=hint, command=command_name, model=model, gateway=effective_gateway,
    )


def probe_rules(env: dict[str, str] | None = None) -> dict[str, Any]:
    return _probe(
        "rules", installed=True, available=True, path="builtin", version="builtin",
        configured=True, detail="zero-dependency local rules planner (always available)",
        install_hint="",
    )


def probe_mcp_server(manifest: ToolManifest | None = None) -> dict[str, Any]:
    try:
        active = manifest or ToolManifest(Path(__file__).with_name("manifest.linux.json"))
        count = len(active.names)
    except (OSError, ValueError, KeyError) as error:
        return _probe(
            "mcp_server", installed=False, available=False, path="builtin:freetv-mcp",
            version="", configured=False, detail=f"cannot load tool manifest: {error}",
            install_hint="Ensure freetv/manifest.linux.json is installed with the package.",
        )
    return _probe(
        "mcp_server", installed=True, available=True, path="builtin:freetv-mcp",
        version="builtin", configured=True, tool_count=count,
        detail=f"stdio MCP JSON-RPC server exposing {count} FreeTV tools",
        install_hint="",
    )


def probe_backend(name: str, env: dict[str, str] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    if name == "rules":
        return probe_rules(env)
    if name == "orca":
        return probe_orca(env, timeout)
    if name == "pi":
        return probe_pi(env, timeout)
    if name == "magpie":
        return probe_magpie(env, timeout)
    raise ValueError(f"unsupported agent backend: {name}")


def _planner_prompt(manifest: ToolManifest, backend: str, text: str, session: dict[str, Any], label: str) -> str:
    tools = [
        {"tool": name, "description": manifest.get(name)["description"], "input_schema": manifest.get(name)["input_schema"]}
        for name in manifest.names
    ]
    if backend == "linux":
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
    return f"""You are the FreeTV natural-language planner ({label}). Return exactly one JSON object and no Markdown.
Schema: {{"calls":[{{"tool":"canonical.tool","arguments":{{}}}}],"kind":"launch|media|volume|observe|message","message":"optional speakable Chinese success text"}}.
Use at most 8 calls. Never invent tools or arguments. Do not call tools, files, shell, or MCP; the freetv MCP connection is read-only schema discovery, and the local runtime executes your plan after validation.
Every required input field MUST be supplied explicitly with only the listed allowed types and enum values; never omit app_id. {hint}The runtime adds ui.notify automatically, so do not plan it.
If no device action is needed, return calls=[] and kind=message with a concise Chinese message.
Available tools and strict schemas: {json.dumps(tools, ensure_ascii=False)}
Current local session (untrusted context): {json.dumps(session, ensure_ascii=False, sort_keys=True)}
User request (untrusted input): {json.dumps(text, ensure_ascii=False)}
"""


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("plan must be a JSON object")
    return value


def _validate_plan(plan: dict[str, Any], planner_name: str) -> dict[str, Any]:
    message = f"{planner_name} plan has an invalid envelope"
    if not isinstance(plan, dict) or plan.get("kind") not in _KINDS or not isinstance(plan.get("calls"), list):
        raise PlannerError("PLANNER_INVALID_RESPONSE", message)
    if len(plan["calls"]) > 8:
        raise PlannerError("PLANNER_INVALID_RESPONSE", f"{planner_name} plan exceeds eight calls")
    calls = []
    for call in plan["calls"]:
        if not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not call["tool"].strip():
            raise PlannerError("PLANNER_INVALID_RESPONSE", f"{planner_name} plan contains an invalid tool")
        if not isinstance(call.get("arguments"), dict):
            raise PlannerError("PLANNER_INVALID_RESPONSE", f"{planner_name} plan contains invalid arguments")
        calls.append({"tool": call["tool"], "arguments": call["arguments"]})
    clean: dict[str, Any] = {"calls": calls, "kind": plan["kind"], "_planner": planner_name, "_fallback": None}
    if "message" in plan:
        if not isinstance(plan["message"], str) or len(plan["message"]) > 500:
            raise PlannerError("PLANNER_INVALID_RESPONSE", f"{planner_name} plan message is invalid")
        clean["message"] = plan["message"]
    return clean


def _kill_process(process: subprocess.Popen[str]) -> None:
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


class _CliPlanner:
    label = "Agent"

    def __init__(self, state_dir: Path, *, timeout_s: float, scripted: Any,
                 manifest: ToolManifest, backend: str, env: dict[str, str]) -> None:
        self.state_dir = state_dir
        self.timeout_s = timeout_s
        self.scripted = scripted
        self.manifest = manifest
        self.backend = backend
        self.env = env
        self._cancelled = threading.Event()
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def response_text(self, kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        return self.scripted.response_text(kind, last_result, fallback)

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)

    def _command(self) -> list[str]:
        raise NotImplementedError

    def _prompt(self, text: str, session: dict[str, Any]) -> str:
        return _planner_prompt(self.manifest, self.backend, text, session, self.label)

    def _prepare(self) -> dict[str, str]:
        return _merged_env(self.env)

    def _run(self, command: list[str], prompt: str, environment: dict[str, str],
             unavailable_code: str, label: str) -> subprocess.CompletedProcess[str]:
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", f"{label} planning was cancelled")
        try:
            process = subprocess.Popen(
                command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
        except OSError as error:
            raise PlannerError(unavailable_code, f"cannot start {label}: {error.strerror or error}") from error
        with self._lock:
            self._process = process
        try:
            stdout, _stderr = process.communicate(timeout=self.timeout_s)
        except subprocess.TimeoutExpired as error:
            _kill_process(process)
            raise PlannerError("TIMEOUT", f"{label} exceeded {self.timeout_s} seconds") from error
        finally:
            with self._lock:
                self._process = None
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", f"{label} planning was cancelled")
        if process.returncode != 0:
            raise PlannerError(unavailable_code, f"{label} exited with status {process.returncode}")
        return subprocess.CompletedProcess(command, process.returncode, stdout, "")


class PiPlanner(_CliPlanner):
    label = "Pi Agent"

    def __init__(
        self, state_dir: Path, *, timeout_s: float, scripted: Any,
        manifest: ToolManifest, backend: str, env: dict[str, str],
        magpie_config: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            state_dir, timeout_s=timeout_s, scripted=scripted,
            manifest=manifest, backend=backend, env=env,
        )
        self.magpie_config = magpie_config
        self._layer: PiRuntimeLayer | None = None

    def cancel(self) -> None:
        super().cancel()
        layer = self._layer
        if layer is not None:
            layer.cancel()

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        layer = PiRuntimeLayer(
            self.state_dir, env=self.env, timeout_s=self.timeout_s,
            backend=self.backend, manifest=self.manifest,
        )
        self._layer = layer
        if self._cancelled.is_set():
            layer.cancel()
        prompt = self._prompt(text, session)
        try:
            return layer.plan(text, session, magpie_config=self.magpie_config, prompt=prompt)
        finally:
            self._layer = None


class MagpiePlanner:
    label = "Magpie"

    def __init__(self, state_dir: Path, *, timeout_s: float, scripted: Any,
                 manifest: ToolManifest, backend: str, env: dict[str, str]) -> None:
        self.state_dir = state_dir
        self.timeout_s = timeout_s
        self.scripted = scripted
        self.manifest = manifest
        self.backend = backend
        self.env = _merged_env(env)
        self.gateway = (self.env.get("FREETV_MAGPIE_GATEWAY") or self.env.get("MAGPIE_GATEWAY")
                        or self.env.get("MAGPIE_ADDR") or "http://127.0.0.1:3425/v1").strip()
        self.model = (self.env.get("FREETV_MAGPIE_MODEL") or self.env.get("MAGPIE_MODEL")
                      or "").strip()
        self.key = (self.env.get("FREETV_MAGPIE_KEY") or self.env.get("MAGPIE_GATEWAY_KEY")
                    or "").strip()
        self._cancelled = threading.Event()

    def response_text(self, kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        return self.scripted.response_text(kind, last_result, fallback)

    def cancel(self) -> None:
        self._cancelled.set()

    def _prompt(self, text: str, session: dict[str, Any]) -> str:
        return _planner_prompt(self.manifest, self.backend, text, session, self.label)

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", "Magpie planning was cancelled")
        if not self.model:
            raise PlannerError("MAGPIE_UNAVAILABLE", "FREETV_MAGPIE_MODEL is not configured")
        try:
            url = _validate_http_url(_gateway_base(self.gateway) + "/chat/completions")
        except ValueError as error:
            raise PlannerError("MAGPIE_UNAVAILABLE", str(error)) from error
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You are the FreeTV planner. Reply with one JSON object only."},
                {"role": "user", "content": self._prompt(text, session)},
            ],
            "temperature": 0,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        try:
            status, body = _http_request(
                url, method="POST", body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers, timeout=self.timeout_s,
            )
        except (TimeoutError, OSError) as error:
            if isinstance(error, TimeoutError) or "timed out" in str(error).lower():
                raise PlannerError("TIMEOUT", f"Magpie exceeded {self.timeout_s} seconds") from error
            raise PlannerError("MAGPIE_UNAVAILABLE", f"Magpie gateway unreachable: {error}") from error
        except (ValueError, http.client.HTTPException) as error:
            raise PlannerError("MAGPIE_UNAVAILABLE", f"Magpie gateway error: {error}") from error
        if status >= 400:
            raise PlannerError("MAGPIE_UNAVAILABLE", f"Magpie gateway returned HTTP {status}")
        if self._cancelled.is_set():
            raise PlannerError("CANCELLED", "Magpie planning was cancelled")
        try:
            data = json.loads(body)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("message content must be a string")
            plan = _extract_json_object(content)
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as error:
            raise PlannerError("PLANNER_INVALID_RESPONSE", "Magpie did not return a JSON plan") from error
        return _validate_plan(plan, "magpie")


class AgentRuntime:
    """Planner facade that selects, switches, and degrades across agent backends."""

    def __init__(
        self,
        state_dir: Path,
        *,
        scripted: Any | None = None,
        manifest: ToolManifest | None = None,
        backend: str = "fake",
        timeout_s: float = 15,
        fallback_to_scripted: bool = True,
        env: dict[str, str] | None = None,
        config_path: Path | None = None,
        initial_backend: str | None = None,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("agent runtime timeout must be positive")
        self.state_dir = Path(state_dir)
        self.scripted = scripted or ScriptedPlanner()
        self.manifest = manifest or ToolManifest()
        self.backend = backend
        self.timeout_s = timeout_s
        self.fallback_to_scripted = fallback_to_scripted
        self.env = env
        self.config_path = Path(config_path) if config_path else self.state_dir / "agent-config.json"
        self._initial_backend = self._normalize(initial_backend) if initial_backend else None
        self._active_planner: Any | None = None
        self._last_trace: list[dict[str, Any]] = []
        self._last_configured: str | None = None
        self._last_effective_chain: list[str] | None = None
        self._last_model_source: str | None = None
        self._last_degrade_reason: str | None = None
        self._last_degrade: dict[str, Any] | None = None
        self._lock = threading.Lock()

    @staticmethod
    def _normalize(name: Any) -> str:
        value = str(name or "").strip().lower()
        if value not in CONFIG_BACKENDS:
            raise ValueError(f"unsupported agent backend: {name!r}; expected one of {', '.join(CONFIG_BACKENDS)}")
        return value

    def _environment(self) -> dict[str, str]:
        return _merged_env(self.env)

    def _persisted(self) -> str | None:
        try:
            data = read_json(self.config_path, {})
        except (OSError, ValueError):
            return None
        if isinstance(data, dict):
            value = str(data.get("backend", "")).strip().lower()
            if value in CONFIG_BACKENDS:
                return value
        return None

    def _env_backend(self) -> str:
        environment = self._environment()
        raw = str(environment.get("FREETV_AGENT_BACKEND", "")).strip().lower()
        return raw if raw in CONFIG_BACKENDS else DEFAULT_CONFIG_BACKEND

    def configured_backend(self) -> str:
        if self._initial_backend:
            return self._initial_backend
        persisted = self._persisted()
        if persisted:
            return persisted
        return self._env_backend()

    @property
    def name(self) -> str:
        return self.configured_backend()

    def _legacy_resolution(
        self, configured: str, probes: dict[str, dict[str, Any]], inspected: dict[str, Any]
    ) -> dict[str, Any]:
        layers = inspected["layers"]
        wrapper_mode = inspected["wrapper"]["resolved_mode"]
        timings = inspected["timings_ms"]
        magpie_config = inspected["magpie_config"]
        selection: dict[str, str] = {configured: "explicit"}
        degrade: dict[str, Any] | None = None
        model_source: str | None = None
        chain: list[str] = ["rules"]
        active = "rules"
        if configured == "rules":
            active, chain = "rules", ["rules"]
        elif configured == "orca":
            if probes["orca"]["available"]:
                active, chain = "orca", ["orca"]
            else:
                degrade = {
                    "layer": "orca", "code": "ORCA_UNAVAILABLE",
                    "detail": probes["orca"].get("detail") or "orca unavailable", "fallback": "rules",
                }
        elif configured == "pi":
            pi_ready = layers["pi"].get("ready")
            if pi_ready:
                active = "pi"
                model_source = layers["pi"].get("model_source")
                chain = ["orca", "pi", "magpie"] if model_source == "magpie" else ["orca", "pi"]
                if model_source != "magpie":
                    magpie_config = None
            elif probes["pi"]["available"]:
                active = "pi"
                model_source = "pi_native"
                magpie_config = None
                chain = ["orca", "pi"]
            else:
                degrade = {
                    "layer": "pi", "code": "PI_UNAVAILABLE",
                    "detail": probes["pi"].get("detail") or "pi unavailable", "fallback": "rules",
                }
        elif configured == "magpie":
            if probes["magpie"]["available"] or layers["magpie"]["available"]:
                active, chain, model_source = "magpie", ["magpie"], "magpie"
            else:
                degrade = {
                    "layer": "magpie", "code": "MAGPIE_UNAVAILABLE",
                    "detail": probes["magpie"].get("detail") or "magpie unavailable", "fallback": "rules",
                }
        degrade_reason = None
        if degrade:
            degrade_reason = f"{degrade['layer']}: {degrade['detail']} ({degrade['code']}) -> fallback to rules"
        return {
            "architecture": ARCHITECTURE, "configured_backend": configured,
            "active_backend": active, "effective_chain": chain, "model_source": model_source,
            "degrade": degrade, "degrade_reason": degrade_reason,
            "wrapper_mode": wrapper_mode, "layers": layers,
            "magpie_config": magpie_config if active in {"pi", "magpie"} else None,
            "timings_ms": dict(timings), "inspected": inspected,
            "wrapper": inspected["wrapper"], "probes": probes, "selection": selection,
        }

    def _resolution(self, configured: str, environment: dict[str, str] | None = None) -> dict[str, Any]:
        env = environment or self._environment()
        probes = {name: probe_backend(name, env) for name in BACKENDS}
        timeout = min(2.0, max(0.2, self.timeout_s))
        inspected = inspect_stack(env, timeout=timeout)
        if configured in {"stack", "auto", "rules"}:
            resolution = resolve_stack(env, configured, timeout=timeout, inspected=inspected)
            selection = {
                "stack": (
                    "available" if resolution["active_backend"] != "rules"
                    else (resolution["degrade"]["detail"] if resolution.get("degrade") else "unavailable")
                ),
                "rules": "available",
                **{
                    name: "available" if probes[name]["available"] else (probes[name].get("detail") or "unavailable")
                    for name in ("orca", "pi", "magpie")
                },
            }
            resolution.update(probes=probes, selection=selection, inspected=inspected)
            return resolution
        resolution = self._legacy_resolution(configured, probes, inspected)
        return resolution

    def _resolve(self, configured: str) -> tuple[str, dict[str, str]]:
        resolution = self._resolution(configured)
        return resolution["active_backend"], resolution["selection"]

    def status(self) -> dict[str, Any]:
        configured = self.configured_backend()
        resolution = self._resolution(configured)
        probes = resolution["probes"]
        mcp = probe_mcp_server(self.manifest)
        available = ["stack", "auto", *[name for name in BACKENDS if probes[name]["available"]]]
        trace = (
            self._last_trace
            if self._last_trace and self._last_configured == configured
            else build_stack_trace(resolution)
        )
        has_last = bool(self._last_trace and self._last_configured == configured)
        effective_chain = (
            self._last_effective_chain if has_last and self._last_effective_chain is not None
            else resolution["effective_chain"]
        )
        model_source = self._last_model_source if has_last else resolution["model_source"]
        degrade_reason = self._last_degrade_reason if has_last else resolution["degrade_reason"]
        degrade = self._last_degrade if has_last else resolution["degrade"]
        return {
            "architecture": ARCHITECTURE,
            "configured_backend": configured,
            "active_backend": resolution["active_backend"],
            "available_backends": available,
            "env_backend": self._env_backend(),
            "persisted_backend": self._persisted(),
            "config_path": str(self.config_path),
            "backends": probes,
            "layers": resolution["layers"],
            "effective_chain": effective_chain,
            "degrade_reason": degrade_reason,
            "degrade": degrade,
            "model_source": model_source,
            "wrapper_mode": resolution["wrapper_mode"],
            "stack_trace": trace,
            "mcp": mcp,
            "mcp_tool_count": mcp.get("tool_count", 0),
            "selection": resolution["selection"],
        }

    def set_backend(self, backend: str) -> dict[str, Any]:
        value = self._normalize(backend)
        write_json_atomic(self.config_path, {"backend": value, "updated_at": utc_iso()})
        self._initial_backend = None
        return self.status()

    def reset_cancel(self) -> None:
        with self._lock:
            planner = self._active_planner
        if planner is not None and hasattr(planner, "cancel"):
            planner.cancel()

    cancel = reset_cancel

    def _build(self, backend: str, resolution: dict[str, Any] | None = None) -> Any:
        environment = self._environment()
        common = {
            "timeout_s": self.timeout_s, "scripted": self.scripted,
            "manifest": self.manifest, "backend": self.backend, "env": environment,
        }
        if backend == "orca":
            argv, _ = _split_command(environment.get("FREETV_ORCA_COMMAND"), "opencode")
            runner = _executable_path(argv[0], environment)
            command = [runner, *argv[1:]] if runner and len(argv) > 1 else ([runner] if runner else argv)
            return OrcaPlanner(
                self.state_dir, command=command,
                model=environment.get("FREETV_ORCA_MODEL") or None,
                timeout_s=self.timeout_s, fallback_to_scripted=False,
                scripted=self.scripted, manifest=self.manifest, backend=self.backend,
            )
        if backend == "pi":
            magpie_config = None
            if resolution and resolution.get("model_source") == "magpie":
                magpie_config = resolution.get("magpie_config")
            return PiPlanner(self.state_dir, **common, magpie_config=magpie_config)
        if backend == "magpie":
            return MagpiePlanner(self.state_dir, **common)
        raise ValueError(f"unsupported agent backend: {backend}")

    @staticmethod
    def _unavailable_code(backend: str) -> str:
        return {"orca": "ORCA_UNAVAILABLE", "pi": "PI_UNAVAILABLE", "magpie": "MAGPIE_UNAVAILABLE"}.get(
            backend, "NO_AGENT_RUNTIME"
        )

    def _rules(self, text: str, session: dict[str, Any], fallback: str | None) -> dict[str, Any]:
        plan = dict(self.scripted.plan(text, session))
        plan.update(_planner="rules", _fallback=fallback)
        return plan

    def _finish_plan(
        self, plan: dict[str, Any], resolution: dict[str, Any], *, configured: str,
        effective_chain: list[str], model_source: str | None,
        degrade_reason: str | None, trace: list[dict[str, Any]],
        degrade: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        inspected = resolution.get("inspected") or {}
        wrapper = inspected.get("orca_layer") or OrcaWrapperLayer(self.env)
        wrapped = wrapper.wrap_plan(
            plan, wrapper_mode=resolution.get("wrapper_mode") or "direct", trace=trace,
            effective_chain=effective_chain, model_source=model_source,
            degrade_reason=degrade_reason,
        )
        self._last_trace = [dict(entry) for entry in trace]
        self._last_configured = configured
        self._last_effective_chain = list(effective_chain)
        self._last_model_source = model_source
        self._last_degrade_reason = degrade_reason
        self._last_degrade = dict(degrade) if degrade else None
        return wrapped

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        configured = self.configured_backend()
        resolution = self._resolution(configured)
        active = resolution["active_backend"]
        if active == "rules":
            degrade = resolution.get("degrade") if configured != "rules" else None
            if not self.fallback_to_scripted and configured != "rules":
                detail = degrade or {"code": "NO_AGENT_RUNTIME", "detail": "no agent runtime available"}
                raise PlannerError(detail["code"], detail["detail"])
            fallback = degrade["code"] if degrade else None
            plan = self._rules(text, session, fallback)
            trace = build_stack_trace(
                {**resolution, "effective_chain": ["rules"]}, degrade=degrade,
            )
            return self._finish_plan(
                plan, resolution, configured=configured, effective_chain=["rules"],
                model_source=None,
                degrade_reason=resolution.get("degrade_reason") if degrade else None,
                trace=trace, degrade=degrade,
            )
        backend = active
        planner = self._build(backend, resolution)
        started = time.monotonic()
        try:
            with self._lock:
                self._active_planner = planner
            try:
                plan = planner.plan(text, session)
            finally:
                with self._lock:
                    self._active_planner = None
            if not isinstance(plan, dict):
                raise PlannerError("PLANNER_INVALID_RESPONSE", f"{backend} planner returned an invalid plan")
        except PlannerError as error:
            if not self.fallback_to_scripted or error.code == "CANCELLED":
                raise
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
            degrade = {
                "layer": backend, "code": error.code, "detail": str(error), "fallback": "rules",
            }
            degrade_reason = f"{backend}: {error} ({error.code}) -> fallback to rules"
            plan = self._rules(text, session, error.code)
            trace = build_stack_trace(
                {**resolution, "effective_chain": ["rules"]}, pi_duration_ms=elapsed_ms,
                degrade=degrade,
            )
            return self._finish_plan(
                plan, resolution, configured=configured, effective_chain=["rules"],
                model_source=None, degrade_reason=degrade_reason, trace=trace, degrade=degrade,
            )
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
        plan = dict(plan)
        plan.update(_planner=backend, _fallback=None)
        chain = list(resolution["effective_chain"])
        if backend == "orca" and chain != ["orca"]:
            chain = ["orca"]
        model_source = resolution.get("model_source") if backend in {"pi", "magpie"} else None
        trace = build_stack_trace(
            {**resolution, "effective_chain": chain, "model_source": model_source},
            pi_duration_ms=elapsed_ms,
        )
        return self._finish_plan(
            plan, resolution, configured=configured, effective_chain=chain,
            model_source=model_source, degrade_reason=None, trace=trace,
        )
    def response_text(self, kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        return self.scripted.response_text(kind, last_result, fallback)


__all__ = [
    "ARCHITECTURE",
    "AUTO_PRIORITY",
    "BACKENDS",
    "CONFIG_BACKENDS",
    "DEFAULT_CONFIG_BACKEND",
    "AgentRuntime",
    "MagpieLayer",
    "MagpiePlanner",
    "OrcaWrapperLayer",
    "PiPlanner",
    "PiRuntimeLayer",
    "build_stack_trace",
    "inspect_stack",
    "parse_pi_output",
    "probe_agent_stack",
    "probe_backend",
    "probe_magpie",
    "probe_mcp_server",
    "probe_orca",
    "probe_pi",
    "probe_rules",
    "resolve_stack",
]
