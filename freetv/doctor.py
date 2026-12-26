"""Read-only health diagnostics for a FreeTV runtime (`freetv doctor`)."""

from __future__ import annotations

import glob
import http.client
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


def _http_json(
    url: str, payload: dict[str, Any] | None = None, timeout: float = 2.0
) -> tuple[int, Any]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"unsupported URL: {url}")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(parts.hostname, port, timeout=timeout)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    body = None if payload is None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    try:
        connection.request("POST" if body is not None else "GET", path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read().decode("utf-8", "replace")
        status = response.status
    finally:
        connection.close()
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw


def _check(name: str, status: str, detail: str, *, critical: bool, **extra: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "critical": critical, "detail": detail, **extra}


def check_kodi(kodi_url: str, timeout: float) -> dict[str, Any]:
    try:
        status, payload = _http_json(
            kodi_url, {"jsonrpc": "2.0", "id": "doctor", "method": "JSONRPC.Ping"}, timeout
        )
    except (OSError, ValueError, http.client.HTTPException) as error:
        return _check("kodi", "fail", f"{kodi_url}: {error}", critical=True)
    if status == 200 and isinstance(payload, dict) and payload.get("result") == "pong":
        return _check("kodi", "ok", f"JSONRPC.Ping -> pong ({kodi_url})", critical=True)
    return _check("kodi", "fail", f"unexpected ping response: {payload!r}", critical=True)


def check_web(web_url: str, timeout: float) -> dict[str, Any]:
    url = web_url.rstrip("/")
    try:
        status, payload = _http_json(url + "/api/status", None, timeout)
    except (OSError, ValueError, http.client.HTTPException) as error:
        return _check("web", "fail", f"{url}/api/status: {error}", critical=True)
    if status == 200 and isinstance(payload, dict) and payload.get("ok") is True:
        planner = payload.get("planner", "unknown")
        return _check("web", "ok", f"{url}/api/status ok (planner={planner})", critical=True, planner=planner)
    detail = "unexpected status response"
    if isinstance(payload, dict) and payload.get("error"):
        detail = f"status error: {payload['error'].get('code', 'unknown')}"
    return _check("web", "fail", f"{url}/api/status: {detail}", critical=True)


def check_jellyfin(env: dict[str, str], timeout: float) -> dict[str, Any]:
    url = env.get("FREETV_JELLYFIN_URL", "").strip()
    has_key = bool(env.get("FREETV_JELLYFIN_API_KEY", "").strip())
    if not url and not has_key:
        return _check("jellyfin", "skipped", "not configured", critical=False, configured=False, reachable=False)
    if not url or not has_key:
        return _check(
            "jellyfin", "warn", "incomplete configuration (URL and API key are both required)",
            critical=False, configured=False, reachable=False,
        )
    try:
        status, _ = _http_json(url.rstrip("/") + "/System/Info/Public", None, timeout)
    except (OSError, ValueError, http.client.HTTPException) as error:
        return _check(
            "jellyfin", "warn", f"configured but unreachable: {error}",
            critical=False, configured=True, reachable=False,
        )
    if 200 <= status < 500:
        suffix = "" if status == 200 else f" (HTTP {status} from /System/Info/Public)"
        return _check("jellyfin", "ok", f"configured and reachable ({url}){suffix}", critical=False, configured=True, reachable=True)
    return _check(
        "jellyfin", "warn", f"configured but health endpoint returned HTTP {status}",
        critical=False, configured=True, reachable=False,
    )


def check_tts(env: dict[str, str]) -> dict[str, Any]:
    backend = (env.get("FREETV_TTS_BACKEND", "auto").strip().lower() or "auto")
    if backend == "none":
        return _check("tts", "skipped", "TTS disabled by configuration", critical=False)
    if env.get("FREETV_TTS_COMMAND", "").strip():
        return _check("tts", "ok", "command backend configured", critical=False)
    if backend == "command":
        return _check("tts", "fail", "FREETV_TTS_BACKEND=command but FREETV_TTS_COMMAND is empty", critical=False)
    for name in ("espeak-ng", "espeak"):
        path = shutil.which(name)
        if path:
            return _check("tts", "ok", f"{name} found at {path}", critical=False, binary=path)
    return _check("tts", "warn", "no local TTS tool found (espeak-ng/espeak)", critical=False)


def _command_available(argv0: str) -> bool:
    if not argv0:
        return False
    if os.path.sep in argv0:
        return Path(argv0).exists()
    return shutil.which(argv0) is not None


def check_asr(env: dict[str, str]) -> dict[str, Any]:
    backend = (env.get("FREETV_ASR_BACKEND", "auto").strip().lower() or "auto")
    command = env.get("FREETV_ASR_COMMAND", "").strip()
    if backend == "none":
        return _check("asr", "skipped", "ASR disabled by configuration", critical=True, backend="none")
    if backend == "command":
        if not command:
            return _check("asr", "fail", "FREETV_ASR_BACKEND=command but FREETV_ASR_COMMAND is empty", critical=True, backend="command")
        try:
            argv = shlex.split(command)
        except ValueError as error:
            return _check("asr", "fail", f"invalid command template: {error}", critical=True, backend="command")
        if not _command_available(argv[0] if argv else ""):
            return _check("asr", "fail", f"ASR command executable not found: {argv[0] if argv else ''}", critical=True, backend="command")
        return _check("asr", "ok", f"command configured ({argv[0]})", critical=True, backend="command")
    if backend == "auto":
        if command:
            try:
                argv = shlex.split(command)
            except ValueError as error:
                return _check("asr", "fail", f"invalid command template: {error}", critical=True, backend="command")
            if not _command_available(argv[0] if argv else ""):
                return _check("asr", "fail", f"ASR command executable not found: {argv[0] if argv else ''}", critical=True, backend="command")
            return _check("asr", "ok", f"configured command ({argv[0]})", critical=True, backend="command")
        for name in ("whisper-cli", "sherpa-onnx"):
            path = shutil.which(name)
            if path:
                return _check("asr", "ok", f"auto-detected {name} at {path}", critical=True, backend=name)
        return _check("asr", "fail", "no ASR command or auto-detected binary available", critical=True, backend="auto")
    return _check("asr", "fail", f"unsupported ASR backend: {backend}", critical=True, backend=backend)


def _find_plugin() -> str | None:
    patterns = (
        "/usr/lib*/fcitx5/voice-input-addon.so",
        "/usr/local/lib*/fcitx5/voice-input-addon.so",
    )
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[0]
    return None


def check_fcitx5(env: dict[str, str]) -> dict[str, Any]:
    binary = shutil.which("fcitx5")
    version = ""
    if binary:
        try:
            process = subprocess.run(
                [binary, "--version"], capture_output=True, text=True, timeout=3, check=False
            )
            lines = [line.strip() for line in (process.stdout or "").splitlines() if line.strip()]
            version = lines[0] if lines else ""
        except (OSError, subprocess.SubprocessError):
            version = ""
    plugin = _find_plugin()
    addon_conf = Path("/usr/share/fcitx5/addon/voiceinput.conf").is_file()
    home = Path(env.get("HOME") or str(Path.home()))
    conf_dir = home / ".config" / "fcitx5" / "conf"
    main_conf = (conf_dir / "voiceinput.conf").is_file()
    volc_conf = (conf_dir / "voiceinput-volcengine.conf").is_file()
    extra = {
        "installed": bool(binary), "version": version, "plugin": plugin,
        "addon_conf": addon_conf, "config_main": main_conf, "config_volcengine": volc_conf,
    }
    from .voice_config import validate_fcitx5_config

    config_probe = validate_fcitx5_config(env)
    extra["config_valid"] = config_probe["ok"]
    extra["config_issues"] = list(config_probe["issues"])
    if binary and plugin:
        return _check("fcitx5", "ok", f"fcitx5 {version or '(version unknown)'}; plugin at {plugin}", critical=False, **extra)
    if binary:
        return _check(
            "fcitx5", "warn", "fcitx5 installed but voice-input plugin is missing", critical=False, **extra
        )
    return _check("fcitx5", "warn", "fcitx5 not installed (optional desktop voice input)", critical=False, **extra)


def check_retroarch(env: dict[str, str]) -> dict[str, Any]:
    from .gaming import GamingManager

    manager = GamingManager(state_dir=None)
    binary = shutil.which(manager.retroarch_bin)
    version = manager.version() if binary else ""
    extra = {"installed": bool(binary), "version": version, "binary": binary or ""}
    if binary:
        return _check("retroarch", "ok", f"retroarch {version or '(version unknown)'} at {binary}", critical=False, **extra)
    return _check(
        "retroarch", "warn", "retroarch not installed (optional gaming mode)", critical=False, **extra,
    )


def check_retroarch_cores(env: dict[str, str]) -> dict[str, Any]:
    from .gaming import GamingManager

    manager = GamingManager(state_dir=None)
    cores = [core["name"] for core in manager.cores()]
    games = [game["id"] for game in manager.games()]
    extra = {"installed": bool(cores), "cores": cores[:20], "core_count": len(cores), "games": games[:20]}
    if cores and games:
        return _check("retroarch_cores", "ok", f"{len(cores)} core(s), {len(games)} game(s): {', '.join(cores[:5])}", critical=False, **extra)
    if cores:
        return _check("retroarch_cores", "warn", f"{len(cores)} core(s) installed but no games in {manager.games_dir}", critical=False, **extra)
    return _check("retroarch_cores", "warn", "no libretro cores found", critical=False, **extra)


def check_systemd() -> dict[str, Any]:
    binary = shutil.which("systemctl")
    if not binary:
        return _check("systemd", "skipped", "systemctl not available", critical=True)
    units = ["freetv-kodi.service", "freetv-web.service"]
    try:
        process = subprocess.run(
            [binary, "is-active", *units], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        return _check("systemd", "skipped", f"systemctl unavailable: {error}", critical=True)
    states = [line.strip() for line in (process.stdout or "").splitlines() if line.strip()]
    stderr = (process.stderr or "").strip()
    if "not been booted with systemd" in stderr:
        return _check("systemd", "skipped", "systemd is not running in this environment", critical=True)
    if process.returncode == 0 and all(state == "active" for state in states) and len(states) == len(units):
        return _check("systemd", "ok", "freetv-kodi.service and freetv-web.service active", critical=True, units=dict(zip(units, states, strict=False)))
    detail = ", ".join(f"{unit}={state}" for unit, state in zip(units, states, strict=False)) or stderr or "unknown state"
    return _check("systemd", "fail", f"services not active: {detail}", critical=True, units=dict(zip(units, states, strict=False)))


_AGENT_LAYER_ROLES = {
    "magpie": "Magpie 模型网关层",
    "pi": "Pi Agent 运行时层",
    "orca": "Orca 包装/编排层",
}


def _agent_check(name: str, env: dict[str, str], timeout: float) -> dict[str, Any]:
    from .agent_runtime import probe_backend

    probe = probe_backend(name, env, timeout)
    status = "ok" if probe["available"] else "warn"
    detail = str(probe.get("detail") or "")
    role = _AGENT_LAYER_ROLES.get(name)
    if role:
        detail = f"{role}: {detail}" if detail else role
    hint = str(probe.get("install_hint") or "")
    if not probe["available"] and hint:
        detail = f"{detail}; install: {hint}" if detail else f"install: {hint}"
    extra = {key: probe[key] for key in ("installed", "available", "path", "version", "configured") if key in probe}
    if hint:
        extra["install_hint"] = hint
    return _check(name, status, detail, critical=False, **extra)


def _stack_check(env: dict[str, str], timeout: float) -> dict[str, Any]:
    from .agent_runtime import probe_agent_stack

    stack = probe_agent_stack(env, timeout=timeout)
    detail = str(stack.get("detail") or "")
    detail = f"端到端组合就绪度: {detail}" if detail else "端到端组合就绪度"
    hint = str(stack.get("install_hint") or "")
    if not stack["available"] and hint:
        detail = f"{detail}; install: {hint}" if detail else f"install: {hint}"
    extra: dict[str, Any] = {
        "installed": stack["installed"],
        "available": stack["available"],
        "architecture": stack["architecture"],
        "effective_chain": stack["effective_chain"],
        "degrade_reason": stack["degrade_reason"],
        "model_source": stack["model_source"],
        "wrapper_mode": stack["wrapper_mode"],
        "layers": {
            name: {
                "ready": bool(layer.get("ready")),
                "available": bool(layer.get("available")),
                "detail": layer.get("detail", ""),
            }
            for name, layer in stack["layers"].items()
        },
    }
    if hint:
        extra["install_hint"] = hint
    return _check("agent_stack", "ok" if stack["available"] else "warn", detail, critical=False, **extra)


def _mcp_server_check() -> dict[str, Any]:
    from .agent_runtime import probe_mcp_server

    probe = probe_mcp_server()
    return _check(
        "mcp_server", "ok" if probe["available"] else "fail", probe["detail"],
        critical=False, available=probe["available"], tool_count=probe.get("tool_count", 0),
    )


def _default_web_url(env: dict[str, str]) -> str:
    host = env.get("FREETV_WEB_HOST", "127.0.0.1")
    port = env.get("FREETV_WEB_PORT", "8090")
    return f"http://{host}:{port}"


def run_doctor(
    options: Any, *, env: dict[str, str] | None = None
) -> dict[str, Any]:
    environment = dict(os.environ if env is None else env)
    timeout = float(getattr(options, "timeout", 2.0) or 2.0)
    kodi_url = getattr(options, "kodi_url", None) or environment.get(
        "FREETV_KODI_URL", "http://127.0.0.1:8080/jsonrpc"
    )
    web_url = getattr(options, "web_url", None) or _default_web_url(environment)
    checks = [
        check_kodi(kodi_url, timeout),
        check_web(web_url, timeout),
        check_jellyfin(environment, timeout),
        check_tts(environment),
        check_asr(environment),
        check_fcitx5(environment),
        check_retroarch(environment),
        check_retroarch_cores(environment),
        check_systemd(),
        _agent_check("orca", environment, timeout),
        _agent_check("pi", environment, timeout),
        _agent_check("magpie", environment, timeout),
        _stack_check(environment, timeout),
        _mcp_server_check(),
    ]
    ok = not any(check["critical"] and check["status"] == "fail" for check in checks)
    return {"ok": ok, "kodi_url": kodi_url, "web_url": web_url, "checks": checks}


def format_report(report: dict[str, Any]) -> list[str]:
    lines = [f"ok: {str(report['ok']).lower()}"]
    for check in report["checks"]:
        label = check["status"].upper()
        critical = "" if check["critical"] else " (optional)"
        lines.append(f"[{label}] {check['name']}{critical}: {check['detail']}")
    return lines
