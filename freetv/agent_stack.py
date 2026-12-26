"""Composition stack for FreeTV agents: Orca wrapper -> Pi runtime -> Magpie gateway.

The three layers are complementary, not mutually exclusive backends:
- Magpie aggregates model subscriptions and exposes a local OpenAI/Anthropic gateway.
- Pi is the agent runtime consuming that gateway (or its own native credentials).
- Orca is the wrapper/envelope layer; when no Orca CLI/runtime is available a
  lightweight built-in wrapper drives the Pi+Magpie stack directly.
The deterministic ``rules`` planner remains the always-available fallback.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ARCHITECTURE = "stack"
LAYER_ORDER = ("orca", "pi", "magpie")
WRAPPER_MODES = ("auto", "cli", "direct")
NODE_MIN_VERSION = (22, 19)


def _runtime():
    # Lazy import avoids a circular import with agent_runtime, which re-exports
    # these layer classes for callers and tests.
    from . import agent_runtime as runtime

    return runtime


def _elapsed_ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000.0, 1)


def _parse_node_version(raw: str) -> tuple[int, ...] | None:
    text = raw.strip().lstrip("vV")
    parts = text.split(".")
    numbers: list[int] = []
    for part in parts[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        numbers.append(int(digits))
    return tuple(numbers) if numbers else None


def _node_info(environment: dict[str, str]) -> tuple[str, bool]:
    runtime = _runtime()
    path = runtime._which("node")
    if not path:
        return "", True
    try:
        process = subprocess.run(
            [path, "--version"], capture_output=True, text=True, timeout=1.0, check=False,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return "", True
    raw = (process.stdout or "").strip()
    parsed = _parse_node_version(raw)
    if parsed is None:
        return "", True
    padded = (*parsed, 0, 0)[:2]
    return raw, padded >= NODE_MIN_VERSION


def _magpie_settings(environment: dict[str, str]) -> dict[str, str]:
    gateway_raw = (
        environment.get("FREETV_MAGPIE_GATEWAY")
        or environment.get("MAGPIE_GATEWAY")
        or environment.get("MAGPIE_ADDR")
        or ""
    ).strip()
    model = (environment.get("FREETV_MAGPIE_MODEL") or environment.get("MAGPIE_MODEL") or "").strip()
    if environment.get("FREETV_MAGPIE_KEY", "").strip():
        key = environment["FREETV_MAGPIE_KEY"].strip()
        key_env = "FREETV_MAGPIE_KEY"
    elif environment.get("MAGPIE_GATEWAY_KEY", "").strip():
        key = environment["MAGPIE_GATEWAY_KEY"].strip()
        key_env = "MAGPIE_GATEWAY_KEY"
    else:
        key, key_env = "", "MAGPIE_GATEWAY_KEY"
    runtime = _runtime()
    raw_gateway = gateway_raw or "http://127.0.0.1:3425/v1"
    try:
        gateway = runtime._gateway_base(raw_gateway)
    except ValueError:
        gateway = raw_gateway
    return {"gateway": gateway, "gateway_raw": raw_gateway, "model": model, "key": key, "key_env": key_env}


class MagpieLayer:
    """Bottom layer: model subscription aggregation gateway."""

    name = "magpie"
    layer = "magpie"
    role = "model-gateway"

    def __init__(self, env: dict[str, str] | None = None, timeout: float = 2.0) -> None:
        self.env = env
        self.timeout = float(timeout)

    def _environment(self) -> dict[str, str]:
        return _runtime()._merged_env(self.env)

    def probe(self) -> dict[str, Any]:
        runtime = _runtime()
        environment = self._environment()
        argv, (command_name, path) = runtime._magpie_command(environment)
        settings = _magpie_settings(environment)
        gateway, model, key = settings["gateway"], settings["model"], settings["key"]
        version = runtime._version(argv, path, environment, self.timeout) if path else ""
        hint = (
            "Use the prebuilt Magpie release binary (magpie-linux-arm64 or magpie-linux-amd64), "
            "run `magpie serve`, add a provider, then set FREETV_MAGPIE_MODEL and "
            "FREETV_MAGPIE_GATEWAY/MAGPIE_GATEWAY_KEY."
        )
        installed = bool(path)
        configured = bool(model)
        if not configured:
            reachable, reason = False, "no Magpie model configured (set FREETV_MAGPIE_MODEL)"
        else:
            try:
                runtime._validate_http_url(gateway)
                reachable, reason = runtime._gateway_health(gateway, key, self.timeout)
            except (OSError, ValueError) as error:
                reachable, reason = False, f"gateway unreachable: {error}"
        available = configured and reachable
        parts: list[str] = []
        if installed:
            parts.append(f"magpie CLI at {path}")
        else:
            parts.append("magpie binary not found on PATH or ~/.local/bin/magpie")
        if configured:
            parts.append(f"{reason} ({gateway}, model {model})")
        else:
            parts.append(reason)
        if not installed and available:
            parts.append("using external/local Magpie gateway without local CLI")
        detail = "; ".join(parts)
        return {
            "name": "magpie", "layer": "magpie", "role": self.role,
            "installed": installed, "available": available, "path": path or "",
            "version": version, "detail": detail, "install_hint": hint,
            "configured": configured, "command": command_name, "model": model,
            "gateway": gateway, "key_configured": bool(key),
            "key_env": settings["key_env"],
        }

    def model_config(self) -> dict[str, str] | None:
        probe = self.probe()
        if not probe["available"]:
            return None
        settings = _magpie_settings(self._environment())
        return {
            "provider": "magpie",
            "base_url": probe["gateway"],
            "api": "openai-completions",
            "api_key_env": settings["key_env"],
            "model": probe["model"],
        }

    def resolve(self) -> dict[str, Any]:
        probe = self.probe()
        config = None
        if probe["available"]:
            settings = _magpie_settings(self._environment())
            config = {
                "provider": "magpie", "base_url": probe["gateway"], "api": "openai-completions",
                "api_key_env": settings["key_env"], "model": probe["model"],
            }
        return {"probe": probe, "config": config, "ready": config is not None}


def _pi_mcp_config(state_dir: Path, *, backend: str) -> dict[str, Any]:
    runtime = _runtime()
    command = [sys.executable, "-m", "freetv", "--state-dir", str(state_dir.resolve())]
    if backend != "fake":
        command.extend(["--backend", backend])
    command.extend(["mcp", "--read-only"])
    return {
        "mcpServers": {
            "freetv": {
                "command": command[0],
                "args": command[1:],
                "env": {"PYTHONPATH": str(runtime.ROOT)},
                "description": "FreeTV TV control tools (read-only schema discovery during planning)",
                "exposure": "deferred",
            }
        }
    }


def build_pi_models_config(magpie_config: dict[str, str]) -> dict[str, Any]:
    key_env = magpie_config.get("api_key_env") or "MAGPIE_GATEWAY_KEY"
    model = magpie_config["model"]
    return {
        "$schema": "https://pi.dev/schemas/models.schema.json",
        "providers": {
            "magpie": {
                "baseUrl": magpie_config["base_url"],
                "api": magpie_config.get("api") or "openai-completions",
                "apiKey": "${" + key_env + "}",
                "models": [{"id": model, "name": f"Magpie ({model})"}],
            }
        },
    }


def _assistant_text(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
        return "".join(parts)
    return ""


def parse_pi_output(raw: str) -> dict[str, Any]:
    """Parse either a plain JSON plan or Pi ``--mode json`` JSONL events."""
    runtime = _runtime()
    text = (raw or "").strip()
    if not text:
        raise runtime.PlannerError("PLANNER_INVALID_RESPONSE", "Pi Agent did not return a JSON plan")
    try:
        direct = runtime._extract_json_object(text)
    except (json.JSONDecodeError, ValueError, TypeError):
        direct = None
    if isinstance(direct, dict) and "kind" in direct and "calls" in direct:
        return runtime._validate_plan(direct, "pi")
    texts: list[str] = []
    plans: list[dict[str, Any]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            event = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(event, dict):
            continue
        event_type = event.get("type")
        if event_type == "message_end":
            candidate = _assistant_text(event.get("message"))
            if candidate:
                texts.append(candidate)
        elif event_type == "agent_end":
            messages = event.get("messages")
            if isinstance(messages, list):
                for message in reversed(messages):
                    if isinstance(message, dict) and message.get("role") == "assistant":
                        candidate = _assistant_text(message)
                        if candidate:
                            texts.append(candidate)
                            break
        elif "kind" in event and "calls" in event:
            plans.append(event)
        elif isinstance(event.get("message"), dict):
            candidate = _assistant_text(event["message"])
            if candidate:
                texts.append(candidate)
    for candidate in reversed(texts):
        try:
            plan = runtime._extract_json_object(candidate)
        except (json.JSONDecodeError, ValueError, TypeError):
            continue
        if isinstance(plan, dict) and "kind" in plan and "calls" in plan:
            return runtime._validate_plan(plan, "pi")
    for plan in reversed(plans):
        return runtime._validate_plan(plan, "pi")
    raise runtime.PlannerError("PLANNER_INVALID_RESPONSE", "Pi Agent did not return a JSON plan")


class PiRuntimeLayer:
    """Middle layer: Pi agent runtime consuming Magpie models or native credentials."""

    name = "pi"
    layer = "pi"
    role = "agent-runtime"

    def __init__(
        self, state_dir: Path | None, *, env: dict[str, str] | None = None,
        timeout_s: float = 15.0, backend: str = "fake", manifest: Any | None = None,
    ) -> None:
        self.state_dir = Path(state_dir) if state_dir is not None else None
        self.env = env
        self.timeout_s = float(timeout_s)
        self.backend = backend
        self.manifest = manifest
        self._cancelled = threading.Event()
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def _environment(self) -> dict[str, str]:
        return _runtime()._merged_env(self.env)

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)

    def reset_cancel(self) -> None:
        self._cancelled.clear()

    def native_config(self) -> dict[str, Any]:
        runtime = _runtime()
        environment = self._environment()
        model = environment.get("FREETV_PI_MODEL", "").strip()
        provider = environment.get("FREETV_PI_PROVIDER", "").strip()
        api_key = environment.get("FREETV_PI_API_KEY", "").strip()
        has_auth = runtime._has_pi_credentials(environment)
        return {
            "model": model, "provider": provider, "api_key": api_key,
            "has_auth": has_auth, "configured": bool(model or api_key or has_auth),
            "model_source": "pi_native",
        }

    def probe(self) -> dict[str, Any]:
        runtime = _runtime()
        environment = self._environment()
        base = runtime.probe_pi(environment, min(2.0, max(0.2, self.timeout_s)))
        node_version, node_ok = _node_info(environment)
        native = self.native_config()
        detail = base["detail"]
        if node_version and not node_ok:
            detail = f"{detail}; Node {node_version} is older than required 22.19"
        elif not node_version and base.get("installed") and not node_ok:
            detail = f"{detail}; Node >= 22.19 is required"
        return {
            **base,
            "layer": "pi", "role": self.role,
            "binary_installed": base.get("installed", False),
            "native_ready": native["configured"],
            "node_version": node_version,
            "node_ok": node_ok,
            "detail": detail,
        }

    def resolve(self, magpie_config: dict[str, str] | None = None) -> dict[str, Any]:
        probe = self.probe()
        native = self.native_config()
        installed = bool(probe.get("installed"))
        node_ok = bool(probe.get("node_ok", True))
        model_source: str | None = None
        if magpie_config:
            model_source = "magpie"
        elif native["configured"]:
            model_source = "pi_native"
        ready = bool(installed and node_ok and model_source)
        detail = probe.get("detail") or ""
        if ready and model_source == "magpie" and magpie_config:
            detail = (
                f"pi CLI at {probe.get('path')} (Node {probe.get('node_version') or 'unknown'}); "
                f"model_source=magpie ({magpie_config['model']} via {magpie_config['base_url']})"
            )
        elif ready and model_source == "pi_native":
            detail = f"{detail}; model_source=pi_native"
        return {
            "ready": ready, "probe": probe, "model_source": model_source if ready else None,
            "native": native, "detail": detail,
        }

    def prepare(self, magpie_config: dict[str, str] | None = None) -> dict[str, Any]:
        if self.state_dir is None:
            raise ValueError("PiRuntimeLayer.prepare requires state_dir")
        runtime = _runtime()
        environment = self._environment()
        agent_dir = self.state_dir / "pi-agent"
        agent_dir.mkdir(parents=True, exist_ok=True)
        mcp_config = _pi_mcp_config(self.state_dir, backend=self.backend)
        legacy_mcp_path = self.state_dir / "pi-agent-mcp.json"
        agent_mcp_path = agent_dir / "mcp.json"
        runtime.write_json_atomic(legacy_mcp_path, mcp_config)
        runtime.write_json_atomic(agent_mcp_path, mcp_config)
        models_path: Path | None = None
        if magpie_config:
            models_path = agent_dir / "models.json"
            runtime.write_json_atomic(models_path, build_pi_models_config(magpie_config))
        else:
            source_raw = environment.get("FREETV_PI_SOURCE_AGENT_DIR") or environment.get("PI_CODING_AGENT_DIR")
            source = Path(source_raw) if source_raw else runtime._home(environment) / ".pi" / "agent"
            for name in ("auth.json", "models.json"):
                source_file = source / name
                target = agent_dir / name
                if source_file.is_file() and not target.exists():
                    with contextlib.suppress(OSError):
                        os.symlink(source_file, target)
        return {
            "environment": environment, "agent_dir": agent_dir, "mcp_config": agent_mcp_path,
            "legacy_mcp_config": legacy_mcp_path, "models_config": models_path,
        }

    def command(
        self, prepared: dict[str, Any], magpie_config: dict[str, str] | None = None,
        environment: dict[str, str] | None = None,
    ) -> list[str]:
        runtime = _runtime()
        env = environment or prepared["environment"]
        argv, _explicit, path = runtime._pi_paths(env)
        base = [path] if path else argv
        if path and len(argv) > 1:
            base = [path, *argv[1:]]
        command = [
            *base, "--print", "--mode", "json", "--no-session", "--no-extensions",
            "--no-skills", "--no-prompt-templates", "--no-builtin-tools",
            "--agent-dir", str(prepared["agent_dir"]), "--mcp-config", str(prepared["mcp_config"]),
        ]
        if magpie_config:
            model = magpie_config["model"]
            provider = magpie_config.get("provider") or "magpie"
            key_env = magpie_config.get("api_key_env") or ""
            api_key = env.get(key_env, "").strip() if key_env else ""
            command.extend(["--model", model, "--provider", provider])
            if api_key:
                command.extend(["--api-key", api_key])
            return command
        model = env.get("FREETV_PI_MODEL", "").strip()
        provider = env.get("FREETV_PI_PROVIDER", "").strip()
        api_key = env.get("FREETV_PI_API_KEY", "").strip()
        if model:
            command.extend(["--model", model])
        if provider and model:
            command.extend(["--provider", provider])
        if api_key and model:
            command.extend(["--api-key", api_key])
        return command

    def _kill_process(self, process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.communicate(timeout=0.5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()

    def plan(
        self, text: str, session: dict[str, Any], *, magpie_config: dict[str, str] | None = None,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        runtime = _runtime()
        environment = self._environment()
        if magpie_config is None:
            resolved = self.resolve(None)
            if not resolved["ready"]:
                raise runtime.PlannerError("PI_UNAVAILABLE", resolved["detail"] or "Pi Agent is unavailable")
        prepared = self.prepare(magpie_config)
        if prompt is None:
            manifest = self.manifest or runtime.ToolManifest()
            prompt = runtime._planner_prompt(manifest, self.backend, text, session, "Pi Agent")
        command = [*self.command(prepared, magpie_config, environment), prompt]
        if self._cancelled.is_set():
            raise runtime.PlannerError("CANCELLED", "Pi Agent planning was cancelled")
        try:
            process = subprocess.Popen(
                command, cwd=runtime.ROOT, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
        except OSError as error:
            raise runtime.PlannerError(
                "PI_UNAVAILABLE", f"cannot start Pi Agent: {error.strerror or error}"
            ) from error
        with self._lock:
            self._process = process
        try:
            stdout, _stderr = process.communicate(timeout=self.timeout_s)
        except subprocess.TimeoutExpired as error:
            self._kill_process(process)
            raise runtime.PlannerError("TIMEOUT", f"Pi Agent exceeded {self.timeout_s} seconds") from error
        finally:
            with self._lock:
                self._process = None
        if self._cancelled.is_set():
            raise runtime.PlannerError("CANCELLED", "Pi Agent planning was cancelled")
        if process.returncode != 0:
            raise runtime.PlannerError("PI_UNAVAILABLE", f"Pi Agent exited with status {process.returncode}")
        return parse_pi_output(stdout or "")


class OrcaWrapperLayer:
    """Top layer: Orca wrapper / session envelope around the Pi+Magpie stack."""

    name = "orca"
    layer = "orca"
    role = "agent-wrapper"

    def __init__(self, env: dict[str, str] | None = None, timeout: float = 2.0) -> None:
        self.env = env
        self.timeout = float(timeout)

    def _environment(self) -> dict[str, str]:
        return _runtime()._merged_env(self.env)

    def mode(self, probe: dict[str, Any] | None = None) -> dict[str, Any]:
        current = probe or self.probe()
        return {
            "requested": current["wrapper_mode"], "resolved": current["resolved_mode"],
            "cli_available": current["cli_available"],
        }

    def probe(self) -> dict[str, Any]:
        runtime = _runtime()
        environment = self._environment()
        base = runtime.probe_orca(environment, self.timeout)
        requested = (environment.get("FREETV_ORCA_WRAPPER_MODE") or "auto").strip().lower()
        if requested not in WRAPPER_MODES:
            requested = "auto"
        cli_available = bool(base.get("available"))
        if requested == "auto":
            resolved = "cli" if cli_available else "direct"
        elif requested == "cli":
            resolved = "cli"
        else:
            resolved = "direct"
        if requested == "cli" and not cli_available:
            available = False
            detail = f"orca wrapper mode=cli requested but Orca CLI/runtime is unavailable: {base['detail']}"
        elif resolved == "cli":
            available = True
            detail = f"orca wrapper mode=cli; {base['detail']}"
        else:
            available = True
            prefix = (
                "orca lightweight wrapper mode=direct driving Pi+Magpie stack"
                if cli_available else
                "orca lightweight wrapper mode=direct (Orca CLI not found; using built-in wrapper) driving Pi+Magpie stack"
            )
            detail = f"{prefix}; {base['detail']}"
        return {
            **base,
            "layer": "orca", "role": self.role,
            "available": available, "configured": True,
            "installed": bool(base.get("installed")),
            "path": base.get("path") or "builtin:orca-wrapper",
            "detail": detail,
            "wrapper_mode": requested, "resolved_mode": resolved,
            "cli_available": cli_available, "cli_path": base.get("cli") or "",
        }

    def wrap_request(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        return {"wrapper": "orca", "request": {"text": text, "session": session}}

    def wrap_plan(
        self, plan: dict[str, Any], *, wrapper_mode: str, trace: list[dict[str, Any]],
        effective_chain: list[str], model_source: str | None,
        degrade_reason: str | None,
    ) -> dict[str, Any]:
        wrapped = dict(plan)
        wrapped.update(
            _orca={
                "wrapper": True, "wrapper_mode": wrapper_mode,
                "effective_chain": list(effective_chain),
            },
            _effective_chain=list(effective_chain),
            _stack_trace=[dict(entry) for entry in trace],
            _model_source=model_source,
            _degrade_reason=degrade_reason,
        )
        return wrapped


def inspect_stack(env: dict[str, str] | None = None, *, timeout: float = 2.0) -> dict[str, Any]:
    started = time.monotonic()
    magpie_layer = MagpieLayer(env, timeout=timeout)
    m_probe = magpie_layer.probe()
    m_config = magpie_layer.model_config() if m_probe["available"] else None
    m_check_ms = _elapsed_ms(started)
    started = time.monotonic()
    pi_layer = PiRuntimeLayer(None, env=env, timeout_s=max(timeout, 2.0))
    pi_resolution = pi_layer.resolve(m_config)
    p_probe = dict(pi_resolution["probe"])
    p_probe["available"] = pi_resolution["ready"]
    p_probe["ready"] = pi_resolution["ready"]
    p_probe["stack_ready"] = pi_resolution["ready"]
    p_probe["model_source"] = pi_resolution["model_source"]
    p_probe["detail"] = pi_resolution["detail"]
    p_probe["native_available"] = bool(pi_resolution["probe"].get("available"))
    p_check_ms = _elapsed_ms(started)
    started = time.monotonic()
    orca_layer = OrcaWrapperLayer(env, timeout=timeout)
    o_probe = orca_layer.probe()
    o_check_ms = _elapsed_ms(started)
    return {
        "architecture": ARCHITECTURE,
        "layers": {"magpie": m_probe, "pi": p_probe, "orca": o_probe},
        "magpie_config": m_config,
        "wrapper": {
            "mode": o_probe["wrapper_mode"], "resolved_mode": o_probe["resolved_mode"],
            "cli_available": o_probe["cli_available"],
        },
        "timings_ms": {"magpie": m_check_ms, "pi": p_check_ms, "orca": o_check_ms},
        "magpie_layer": magpie_layer,
        "pi_layer": pi_layer,
        "orca_layer": orca_layer,
    }


def _degrade(layer: str, code: str, detail: str) -> dict[str, Any]:
    return {"layer": layer, "code": code, "detail": detail, "fallback": "rules"}


def _degrade_reason(degrade: dict[str, Any] | None) -> str | None:
    if not degrade:
        return None
    return f"{degrade['layer']}: {degrade['detail']} ({degrade['code']}) -> fallback to rules"


def resolve_stack(
    env: dict[str, str] | None = None, configured: str = "stack", *,
    timeout: float = 2.0, inspected: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve the effective chain for ``stack`` or ``auto`` without executing a plan."""
    info = inspected or inspect_stack(env, timeout=timeout)
    layers = info["layers"]
    p = layers["pi"]
    wrapper = info["wrapper"]
    chain: list[str]
    active = "rules"
    model_source: str | None = None
    degrade: dict[str, Any] | None = None
    if configured == "rules":
        chain = ["rules"]
    elif configured == "stack":
        if wrapper["resolved_mode"] == "cli":
            if layers["orca"]["available"]:
                chain, active = ["orca"], "orca"
            else:
                degrade = _degrade("orca", "ORCA_UNAVAILABLE", layers["orca"]["detail"])
                chain = ["rules"]
        else:
            if not p["installed"]:
                degrade = _degrade("pi", "PI_UNAVAILABLE", layers["pi"]["detail"])
                chain = ["rules"]
            elif not p["node_ok"]:
                degrade = _degrade(
                    "pi", "PI_UNAVAILABLE",
                    f"Node {layers['pi'].get('node_version') or '(unknown)'} is below required 22.19",
                )
                chain = ["rules"]
            elif not p["ready"]:
                detail = (
                    f"{layers['magpie']['detail']}; pi has no native credentials "
                    "(set FREETV_PI_API_KEY or configure pi auth.json/FREETV_PI_MODEL)"
                )
                degrade = _degrade("magpie", "MAGPIE_UNAVAILABLE", detail)
                chain = ["rules"]
            else:
                model_source = p["model_source"]
                chain = ["orca", "pi", "magpie"] if model_source == "magpie" else ["orca", "pi"]
                active = "pi"
    elif configured == "auto":
        if wrapper["cli_available"]:
            chain, active = ["orca"], "orca"
        elif p["ready"]:
            model_source = p["model_source"]
            chain = ["orca", "pi", "magpie"] if model_source == "magpie" else ["orca", "pi"]
            active = "pi"
        elif layers["magpie"]["available"] and info["magpie_config"]:
            chain, active, model_source = ["magpie"], "magpie", "magpie"
        else:
            details: list[str] = []
            if not p["installed"]:
                details.append(f"pi: {layers['pi']['detail']}")
            if not layers["magpie"]["available"]:
                details.append(f"magpie: {layers['magpie']['detail']}")
            if p["installed"] and not p["ready"]:
                details.append("pi: no model/credentials configured")
            degrade = _degrade("stack", "NO_AGENT_RUNTIME", "; ".join(details) or "no agent runtime available")
            chain = ["rules"]
    else:
        raise ValueError(f"resolve_stack supports stack/auto/rules, got {configured!r}")
    return {
        "architecture": ARCHITECTURE, "configured_backend": configured,
        "active_backend": active, "effective_chain": chain, "model_source": model_source,
        "degrade": degrade, "degrade_reason": _degrade_reason(degrade),
        "wrapper_mode": wrapper["resolved_mode"], "layers": layers,
        "magpie_config": info["magpie_config"] if active in {"pi", "magpie"} else None,
        "timings_ms": dict(info["timings_ms"]), "wrapper": wrapper,
    }


def build_stack_trace(
    resolution: dict[str, Any], *, pi_duration_ms: float = 0.0,
    degrade: dict[str, Any] | None = None, pi_detail: str = "",
) -> list[dict[str, Any]]:
    chain = resolution.get("effective_chain") or ["rules"]
    timings = resolution.get("timings_ms") or {}
    effective_degrade = degrade if degrade is not None else resolution.get("degrade")
    layer = effective_degrade["layer"] if effective_degrade else None
    entries: list[dict[str, Any]] = []
    if chain == ["rules"]:
        for name in LAYER_ORDER:
            if name == "orca":
                status = "degraded" if layer == "orca" else "ok"
            elif name == "pi":
                status = "degraded" if layer == "pi" else "skipped"
            else:
                status = "degraded" if layer == "magpie" else "skipped"
            detail = effective_degrade["detail"] if effective_degrade and layer == name else ""
            entries.append({
                "layer": name, "status": status,
                "duration_ms": timings.get(name, 0.0), "detail": detail,
            })
        entries.append({
            "layer": "rules", "status": "ok", "duration_ms": 0.0,
            "detail": resolution.get("degrade_reason") if effective_degrade else "deterministic rules planner",
        })
        return entries
    if chain == ["orca"]:
        entries.append({
            "layer": "orca", "status": "ok", "duration_ms": timings.get("orca", 0.0),
            "detail": f"orca wrapper mode={resolution.get('wrapper_mode')} (Orca CLI/runtime)",
        })
        entries.append({
            "layer": "pi", "status": "skipped", "duration_ms": timings.get("pi", 0.0),
            "detail": "delegated to Orca CLI runtime",
        })
        entries.append({
            "layer": "magpie", "status": "skipped", "duration_ms": timings.get("magpie", 0.0),
            "detail": "model routing managed by Orca CLI runtime",
        })
        return entries
    if chain == ["magpie"]:
        entries.append({
            "layer": "orca", "status": "skipped", "duration_ms": timings.get("orca", 0.0),
            "detail": "standalone legacy Magpie planner",
        })
        entries.append({
            "layer": "pi", "status": "skipped", "duration_ms": timings.get("pi", 0.0),
            "detail": "not used in standalone Magpie mode",
        })
        entries.append({
            "layer": "magpie", "status": "ok", "duration_ms": timings.get("magpie", 0.0),
            "detail": "direct HTTP gateway planning",
        })
        return entries
    model_source = resolution.get("model_source")
    pi_status = "ok"
    pi_duration = pi_duration_ms
    pi_layer_detail = pi_detail or f"model_source={model_source}"
    if effective_degrade and layer == "pi":
        pi_status = "degraded"
        pi_duration = pi_duration_ms or timings.get("pi", 0.0)
        pi_layer_detail = effective_degrade["detail"]
    entries.append({
        "layer": "orca", "status": "ok", "duration_ms": timings.get("orca", 0.0),
        "detail": f"orca wrapper mode={resolution.get('wrapper_mode')}",
    })
    entries.append({
        "layer": "pi", "status": pi_status, "duration_ms": pi_duration,
        "detail": pi_layer_detail, "model_source": model_source,
    })
    if model_source == "magpie":
        entries.append({
            "layer": "magpie", "status": "ok", "duration_ms": timings.get("magpie", 0.0),
            "detail": "local Magpie gateway delivering model endpoint to Pi",
        })
    else:
        entries.append({
            "layer": "magpie", "status": "skipped", "duration_ms": timings.get("magpie", 0.0),
            "detail": "Pi native credentials in use (Magpie gateway not required)",
        })
    return entries


def preview_stack(env: dict[str, str] | None = None, *, configured: str = "stack",
                  timeout: float = 2.0, inspected: dict[str, Any] | None = None) -> dict[str, Any]:
    info = inspected or inspect_stack(env, timeout=timeout)
    resolution = resolve_stack(env, configured if configured in {"stack", "auto", "rules"} else "stack",
                               timeout=timeout, inspected=info)
    trace = build_stack_trace(resolution)
    return {**resolution, "stack_trace": trace, "inspected": info}


def probe_agent_stack(
    env: dict[str, str] | None = None, *, timeout: float = 2.0,
    safe: bool = True,
) -> dict[str, Any]:
    """Probe the whole stack for doctor/probe reporting without executing a planner."""
    info = inspect_stack(env, timeout=timeout)
    resolution = resolve_stack(env, "stack", timeout=timeout, inspected=info)
    ready = resolution["active_backend"] != "rules"
    layers = info["layers"]
    detail = (
        f"effective_chain={' -> '.join(resolution['effective_chain'])}; "
        f"magpie={'ready' if layers['magpie']['available'] else 'unavailable'}, "
        f"pi={'ready' if layers['pi']['ready'] else 'unavailable'}, "
        f"orca={'ready' if layers['orca']['available'] else 'unavailable'}"
    )
    if resolution["degrade_reason"]:
        detail += f"; degrade: {resolution['degrade_reason']}"
    return {
        "name": "agent_stack", "layer": "stack", "role": "end-to-end-stack",
        "installed": any(layers[name]["installed"] for name in ("magpie", "pi")),
        "available": ready, "ready": ready,
        "path": " -> ".join(resolution["effective_chain"]),
        "version": ARCHITECTURE, "configured": True,
        "detail": detail, "install_hint": "Run scripts/install-agent-runtimes.sh --install or keep rules fallback.",
        "architecture": ARCHITECTURE,
        "effective_chain": resolution["effective_chain"],
        "active_backend": resolution["active_backend"],
        "degrade_reason": resolution["degrade_reason"],
        "degrade": resolution["degrade"],
        "model_source": resolution["model_source"],
        "wrapper_mode": resolution["wrapper_mode"],
        "layers": layers,
        "stack_trace": build_stack_trace(resolution),
    }
