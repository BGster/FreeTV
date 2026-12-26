"""Secret-safe configuration and readiness probes for the voice input chain.

The Fcitx5 plugin stores Volcengine credentials either in its ``0600`` config
file or receives them from environment variables when ``--config-only`` runs.
Every helper in this module returns booleans, status labels and non-secret
metadata only: credential values are never returned, formatted or logged.
"""

from __future__ import annotations

import glob
import os
import shlex
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

DEFAULT_CONF_DIR = Path(".config") / "fcitx5" / "conf"
EXPECTED_VOLC_PERMISSIONS = 0o600
_AUTO_ASR_BINARIES = ("whisper-cli", "sherpa-onnx")
_ESPEAK_BINARIES = ("espeak-ng", "espeak")
_PLUGIN_PATTERNS = (
    "/usr/lib/*/fcitx5/voice-input-addon.so",
    "/usr/lib/fcitx5/voice-input-addon.so",
    "/usr/local/lib/*/fcitx5/voice-input-addon.so",
    "/usr/local/lib/fcitx5/voice-input-addon.so",
)

WhichFn = Callable[[str], str | None]


def parse_key_value_file(path: Path) -> dict[str, str]:
    """Parse the flat ``Key=Value`` config format used by fcitx5-voice-input."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _resolve_conf_dir(
    env: Mapping[str, str], home: str | os.PathLike[str] | None, conf_dir: str | os.PathLike[str] | None
) -> Path:
    if conf_dir is not None:
        return Path(conf_dir).expanduser()
    base = Path(home) if home is not None else Path(env.get("HOME") or str(Path.home()))
    return base / DEFAULT_CONF_DIR


def _env_credentials_present(env: Mapping[str, str], auth_mode: str) -> bool:
    if auth_mode == "api_key":
        return bool(env.get("FREETV_VOLC_API_KEY", "").strip())
    if auth_mode == "app_access_key":
        return bool(
            env.get("FREETV_VOLC_APP_KEY", "").strip()
            and env.get("FREETV_VOLC_ACCESS_KEY", "").strip()
        )
    return False


def _file_credentials_present(conf: Mapping[str, str], auth_mode: str) -> bool:
    if auth_mode == "api_key":
        return bool(conf.get("ApiKey", "").strip())
    if auth_mode == "app_access_key":
        return bool(
            conf.get("AppKey", "").strip() and conf.get("AccessKey", "").strip()
        )
    return False


def validate_fcitx5_config(
    env: Mapping[str, str] | None = None,
    *,
    home: str | os.PathLike[str] | None = None,
    conf_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Inspect the Fcitx5 voice-input config skeleton without exposing secrets."""
    environment = dict(os.environ if env is None else env)
    directory = _resolve_conf_dir(environment, home, conf_dir)
    main_path = directory / "voiceinput.conf"
    volc_path = directory / "voiceinput-volcengine.conf"
    main_conf = parse_key_value_file(main_path)
    volc_conf = parse_key_value_file(volc_path)
    main_present = main_path.is_file()
    volc_present = volc_path.is_file()
    issues: list[str] = []
    warnings: list[str] = []

    if not main_present:
        issues.append("voiceinput.conf is missing")
    active_backend = main_conf.get("ActiveBackend", "")
    if main_present:
        if not active_backend:
            issues.append("ActiveBackend is missing")
        elif active_backend != "volcengine":
            issues.append(f"ActiveBackend is {active_backend!r}, expected 'volcengine'")

    if not volc_present:
        issues.append("voiceinput-volcengine.conf is missing")
    endpoint = volc_conf.get("Endpoint", "")
    endpoint_valid = endpoint.startswith(("wss://", "ws://"))
    if volc_present:
        if not endpoint:
            issues.append("Endpoint is missing")
        elif not endpoint_valid:
            issues.append("Endpoint must start with wss:// or ws://")
    auth_mode = volc_conf.get("AuthMode", "")
    auth_mode_valid = auth_mode in {"api_key", "app_access_key"}
    if volc_present:
        if not auth_mode:
            issues.append("AuthMode is missing")
        elif not auth_mode_valid:
            issues.append(f"unsupported AuthMode: {auth_mode!r}")

    env_credentials = _env_credentials_present(environment, auth_mode)
    file_credentials = _file_credentials_present(volc_conf, auth_mode)
    credentials_ok = env_credentials or file_credentials
    if env_credentials:
        credential_source = "env"
    elif file_credentials:
        credential_source = "config"
        warnings.append(
            "credentials are stored in config but FREETV_VOLC_* environment variables are not exported"
        )
    else:
        credential_source = "none"
    if auth_mode_valid and not credentials_ok:
        issues.append(f"credentials are missing for AuthMode={auth_mode}")

    volc_mode: str | None = None
    permissions_ok = False
    if volc_present:
        try:
            mode = volc_path.stat().st_mode & 0o777
            volc_mode = f"{mode:03o}"
            permissions_ok = mode == EXPECTED_VOLC_PERMISSIONS
        except OSError:
            volc_mode = None
        if not permissions_ok:
            issues.append("voiceinput-volcengine.conf permissions must be 0600")

    return {
        "ok": not issues,
        "issues": issues,
        "warnings": warnings,
        "config_dir": str(directory),
        "main_conf": main_present,
        "volc_conf": volc_present,
        "active_backend": active_backend,
        "endpoint_configured": bool(endpoint),
        "endpoint_valid": endpoint_valid,
        "auth_mode": auth_mode,
        "auth_mode_valid": auth_mode_valid,
        "credential_env": env_credentials,
        "credential_file": file_credentials,
        "credentials_configured": credentials_ok,
        "credential_source": credential_source,
        "volc_mode": volc_mode,
        "permissions_ok": permissions_ok,
    }


def _command_available(argv0: str, which: WhichFn) -> bool:
    if not argv0:
        return False
    if os.path.sep in argv0:
        return Path(argv0).exists()
    return which(argv0) is not None


def _probe_asr(env: Mapping[str, str], which: WhichFn) -> dict[str, Any]:
    backend = env.get("FREETV_ASR_BACKEND", "auto").strip().lower() or "auto"
    command = env.get("FREETV_ASR_COMMAND", "").strip()
    if backend == "none":
        return {
            "backend": "none",
            "status": "skipped",
            "available": False,
            "skipped": True,
            "detail": "ASR disabled by configuration",
        }
    if backend == "command" or (backend == "auto" and command):
        if not command:
            return {
                "backend": "command",
                "status": "fail",
                "available": False,
                "detail": "FREETV_ASR_BACKEND=command but FREETV_ASR_COMMAND is empty",
            }
        try:
            argv = shlex.split(command)
        except ValueError as error:
            return {
                "backend": "command",
                "status": "fail",
                "available": False,
                "detail": f"invalid command template: {error}",
            }
        executable = argv[0] if argv else ""
        available = _command_available(executable, which)
        return {
            "backend": "command",
            "status": "ok" if available else "fail",
            "available": available,
            "executable": executable,
            "detail": (
                f"command configured ({executable})"
                if available
                else f"ASR command executable not found: {executable}"
            ),
        }
    if backend == "auto":
        for name in _AUTO_ASR_BINARIES:
            path = which(name)
            if path:
                return {
                    "backend": name,
                    "status": "ok",
                    "available": True,
                    "executable": name,
                    "path": path,
                    "detail": f"auto-detected {name} at {path}",
                }
        return {
            "backend": "auto",
            "status": "fail",
            "available": False,
            "detail": "no ASR command or auto-detected binary available",
        }
    return {
        "backend": backend,
        "status": "fail",
        "available": False,
        "detail": f"unsupported ASR backend: {backend}",
    }


def _probe_tts(env: Mapping[str, str], which: WhichFn) -> dict[str, Any]:
    backend = env.get("FREETV_TTS_BACKEND", "auto").strip().lower() or "auto"
    command = env.get("FREETV_TTS_COMMAND", "").strip()
    if backend == "none":
        return {
            "backend": "none",
            "status": "skipped",
            "available": False,
            "skipped": True,
            "detail": "TTS disabled by configuration",
        }
    if backend not in {"auto", "espeak", "command"}:
        return {
            "backend": backend,
            "status": "fail",
            "available": False,
            "detail": f"unsupported TTS backend: {backend}",
        }
    if backend == "command" or (backend == "auto" and command):
        if not command:
            return {
                "backend": "command",
                "status": "fail",
                "available": False,
                "detail": "FREETV_TTS_BACKEND=command but FREETV_TTS_COMMAND is empty",
            }
        try:
            argv = shlex.split(command)
        except ValueError as error:
            return {
                "backend": "command",
                "status": "fail",
                "available": False,
                "detail": f"invalid command template: {error}",
            }
        executable = argv[0] if argv else ""
        available = _command_available(executable, which)
        return {
            "backend": "command",
            "status": "ok" if available else "warn",
            "available": available,
            "executable": executable,
            "detail": (
                f"command configured ({executable})"
                if available
                else f"TTS command executable not found: {executable}"
            ),
        }
    for name in _ESPEAK_BINARIES:
        path = which(name)
        if path:
            return {
                "backend": name,
                "status": "ok",
                "available": True,
                "executable": name,
                "path": path,
                "detail": f"{name} found at {path}",
            }
    return {
        "backend": "none",
        "status": "warn",
        "available": False,
        "detail": "no local TTS tool found (espeak-ng/espeak)",
    }


def find_voice_input_plugin() -> str | None:
    for pattern in _PLUGIN_PATTERNS:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[0]
    return None


def probe_voice_pipeline(
    env: Mapping[str, str] | None = None,
    *,
    home: str | os.PathLike[str] | None = None,
    conf_dir: str | os.PathLike[str] | None = None,
    which: WhichFn | None = None,
) -> dict[str, Any]:
    """Read-only readiness probe for Fcitx5 config, WAV ASR and local TTS."""
    environment = dict(os.environ if env is None else env)
    resolver: WhichFn = which if which is not None else shutil.which
    config = validate_fcitx5_config(environment, home=home, conf_dir=conf_dir)
    asr = _probe_asr(environment, resolver)
    tts = _probe_tts(environment, resolver)
    binary = resolver("fcitx5")
    plugin = find_voice_input_plugin()
    blocking = list(config["issues"])
    warnings = list(config["warnings"])
    if asr["status"] == "fail":
        blocking.append(asr["detail"])
    if tts["status"] == "warn":
        warnings.append(tts["detail"])
    if tts["status"] == "fail":
        blocking.append(tts["detail"])
    return {
        "ok": not blocking,
        "issues": blocking,
        "warnings": warnings,
        "fcitx5": {
            "binary": binary,
            "plugin": plugin,
            "config": config,
        },
        "asr": asr,
        "tts": tts,
    }
