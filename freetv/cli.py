"""Command/key-triggered entry point; no listener or resident service."""

from __future__ import annotations

import argparse
import json
import os
import sys
import unittest
from pathlib import Path
from typing import Any

from .adb import AdbIntentTransport
from .agent_runtime import AgentRuntime
from .audit import AuditLog
from .confirmations import ConfirmationError, ConfirmationStore
from .errors import user_message_for_error
from .gateway import ToolGateway
from .jellyfin import JellyfinClient
from .linux import LinuxDeviceTransport
from .linux_planner import LinuxScriptedPlanner
from .manifest import ToolManifest
from .mcp import McpServer
from .orca_planner import OrcaPlanner, opencode_mcp_config
from .planner import ScriptedPlanner
from .session import PLANNER_TIMEOUT_SECONDS, Stage0Session
from .transport import DeviceTransport, FakeDeviceTransport, TransportError
from .util import dump_json
from .voice import MAX_WAV_BYTES, VoiceError, VoicePipeline


def _env_bool(name: str, default: bool = True) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _env_paths(name: str) -> list[Path]:
    raw = os.environ.get(name, "")
    return [Path(item) for item in raw.split(os.pathsep) if item.strip()]


def _planner_options(command: argparse.ArgumentParser) -> None:
    default = os.environ.get("FREETV_PLANNER") or os.environ.get("FREETV_AGENT_BACKEND") or "scripted"
    command.add_argument("--planner", choices=["scripted", "stack", "orca", "auto", "pi", "magpie", "rules"], default=default)
    command.add_argument("--orca-command", default=os.environ.get("FREETV_ORCA_COMMAND", "opencode"), help="Orca/OpenCode executable and optional global arguments")
    command.add_argument("--orca-model", default=os.environ.get("FREETV_ORCA_MODEL") or None, help="optional Orca/OpenCode model id")
    command.add_argument("--planner-timeout", type=float, default=float(os.environ.get("FREETV_PLANNER_TIMEOUT", "15")), help="agent planner timeout in seconds")
    command.add_argument("--no-planner-fallback", dest="planner_fallback", action="store_false", default=_env_bool("FREETV_PLANNER_FALLBACK"), help="disable fallback to rules when the agent backend is unavailable")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="freetv-tool", description="FreeTV Stage 0 offline five-tool runtime")
    parser.add_argument("--state-dir", type=Path, default=Path(".freetv"), help="local audit, confirmation and mock state")
    parser.add_argument("--backend", choices=["fake", "adb", "linux"], default="fake")
    parser.add_argument("--serial", help="optional ADB device serial")
    parser.add_argument("--kodi-url", default=os.environ.get("FREETV_KODI_URL", "http://127.0.0.1:8080/jsonrpc"))
    parser.add_argument("--media-dir", type=Path, default=Path(os.environ.get("FREETV_MEDIA_DIR", "/var/lib/freetv/media")))
    parser.add_argument("--media-dirs", default=os.environ.get("FREETV_MEDIA_DIRS", ""), help="optional path-separated additional media directories")
    parser.add_argument("--iptv-playlist", default=os.environ.get("FREETV_IPTV_PLAYLIST", ""), help="optional path-separated M3U/M3U8 playlist files")
    parser.add_argument("--iptv-dir", type=Path, default=Path(os.environ.get("FREETV_IPTV_DIR", "/var/lib/freetv/iptv")))
    parser.add_argument("--jellyfin-url", default=os.environ.get("FREETV_JELLYFIN_URL", ""), help="optional Jellyfin server base URL")
    parser.add_argument("--jellyfin-api-key", default=os.environ.get("FREETV_JELLYFIN_API_KEY", ""), help="Jellyfin API key (prefer env)")
    parser.add_argument("--jellyfin-user-id", default=os.environ.get("FREETV_JELLYFIN_USER_ID", ""), help="optional Jellyfin user id for /Users/{id}/Items")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("list", help="print the static five-tool manifest")
    call = commands.add_parser("call", help="call one canonical tool and print its envelope")
    call.add_argument("tool")
    call.add_argument("--args", default="{}", help="JSON object; defaults are applied by the manifest")
    call.add_argument("--call-id")
    call.add_argument("--session-id")
    call.add_argument("--trace-id")
    call.add_argument("--actor", default="local-user")
    call.add_argument("--source", choices=["text", "key", "voice", "orca"], default="text")

    confirm = commands.add_parser("confirm", help="approve or deny a pending R2 confirmation")
    confirm.add_argument("confirm_id")
    decision = confirm.add_mutually_exclusive_group(required=True)
    decision.add_argument("--approve", action="store_true")
    decision.add_argument("--deny", action="store_true")

    run = commands.add_parser("run", help="run one Planner turn and exit")
    run.add_argument("--text", required=True)
    run.add_argument("--session-id")
    run.add_argument("--source", choices=["text", "key", "voice"], default="text")
    run.add_argument("--wake-key", choices=["wakeup", "dpad_center", "enter"], help="inject one key before planning")
    _planner_options(run)

    voice = commands.add_parser("voice", help="transcribe one offline WAV and run one Planner turn")
    voice.add_argument("--wav", type=Path, required=True)
    voice.add_argument("--session-id")
    _planner_options(voice)

    demo = commands.add_parser("demo", help="run the canonical 流浪地球 chain, then observe text state")
    demo.add_argument("--session-id")
    demo.add_argument("--wake-key", choices=["wakeup", "dpad_center", "enter"])
    _planner_options(demo)

    web = commands.add_parser("web", help="serve the minimal Linux TV Web Remote and AI assistant")
    web.add_argument("--host", default=os.environ.get("FREETV_WEB_HOST", "127.0.0.1"))
    web.add_argument("--port", type=int, default=int(os.environ.get("FREETV_WEB_PORT", "8090")))
    _planner_options(web)

    gaming = commands.add_parser("gaming", help="control the RetroArch gaming mode on the shared Xvfb display")
    gaming.add_argument("gaming_action", choices=["status", "launch", "stop", "input", "config"])
    gaming.add_argument("--game", default=None, help="game id/title to launch (default: first available game)")
    gaming.add_argument("--core", default=None, help="libretro core name (default: inferred from the rom suffix)")
    gaming.add_argument("--action", dest="input_action", default=None, help="input action for 'gaming input' (d-pad/a/b/x/y/start/select or pause/menu/reset/save_state/load_state)")
    gaming.add_argument("--hold-ms", type=int, default=120, help="key hold duration in ms for button inputs (20..5000)")
    gaming.add_argument("--set", dest="config_updates", action="append", default=[], metavar="KEY=VALUE", help="config key=value to persist (repeatable)")

    mcp = commands.add_parser("mcp", help="serve MCP JSON-RPC on stdio until EOF")
    mcp.add_argument("--read-only", action="store_true", help="expose schemas but reject tools/call for untrusted planning clients")
    config = commands.add_parser("mcp-config", help="print an isolated OpenCode config for registering the FreeTV MCP server")
    config.add_argument("--read-only", action="store_true")
    doctor = commands.add_parser("doctor", help="run read-only health checks for the FreeTV runtime")
    doctor.add_argument("--json", dest="as_json", action="store_true", help="print the report as JSON")
    doctor.add_argument("--web-url", default=None, help="Web Remote base URL (default: FREETV_WEB_HOST/FREETV_WEB_PORT)")
    doctor.add_argument("--timeout", type=float, default=2.0, help="per-check HTTP timeout in seconds")
    commands.add_parser("verify", help="run the complete offline acceptance suite")
    iptv = commands.add_parser("iptv-sync", help="fetch public M3U playlists, probe live streams and write live.m3u")
    iptv.add_argument("--output", type=Path, default=None, help="output M3U path (default: <--iptv-dir>/live.m3u)")
    iptv.add_argument("--source-url", action="append", default=[], help="custom M3U source URL (repeatable; env FREETV_IPTV_SOURCE_URLS)")
    iptv.add_argument("--max-channels", type=int, default=15, help="maximum number of live channels to keep")
    iptv.add_argument("--timeout", type=float, default=6.0, help="per-channel HTTP/ffprobe timeout in seconds")
    iptv.add_argument("--workers", type=int, default=12, help="concurrent probe workers")
    iptv.add_argument("--probe-limit", type=int, default=120, help="maximum candidate channels to probe")
    iptv.add_argument("--max-probe-ms", type=float, default=None,
                      help="slow-source threshold in ms (default: FREETV_IPTV_MAX_PROBE_MS or 4000)")
    iptv.add_argument("--health-check", action="store_true",
                      help="persist channel health state and quarantine repeatedly failing sources")
    iptv.add_argument("--cache-path", type=Path, default=None,
                      help="channel health cache path (default: <output dir>/iptv-health.json)")
    return parser


def _manifest(options: argparse.Namespace) -> ToolManifest:
    return ToolManifest(Path(__file__).with_name("manifest.linux.json")) if options.backend == "linux" else ToolManifest()


def _transport(options: argparse.Namespace) -> DeviceTransport:
    if options.backend == "adb":
        return AdbIntentTransport(serial=options.serial)
    if options.backend == "linux":
        media_dirs = [options.media_dir, *_env_paths("FREETV_MEDIA_DIRS")]
        media_dirs += [Path(item) for item in str(getattr(options, "media_dirs", "") or "").split(os.pathsep) if item.strip()]
        playlists = _env_paths("FREETV_IPTV_PLAYLIST")
        playlists += [Path(item) for item in str(getattr(options, "iptv_playlist", "") or "").split(os.pathsep) if item.strip()]
        url = getattr(options, "jellyfin_url", "") or ""
        api_key = getattr(options, "jellyfin_api_key", "") or ""
        jellyfin = JellyfinClient(url, api_key, getattr(options, "jellyfin_user_id", "") or None) if url and api_key else None
        return LinuxDeviceTransport(
            options.kodi_url,
            media_dirs=media_dirs,
            iptv_playlist=playlists,
            iptv_dir=getattr(options, "iptv_dir", None),
            jellyfin=jellyfin,
            state_dir=options.state_dir,
        )
    return FakeDeviceTransport(options.state_dir)


def _gateway(options: argparse.Namespace) -> ToolGateway:
    return ToolGateway(
        _transport(options), options.state_dir,
        audit=AuditLog(options.state_dir / "audit.jsonl"), manifest=_manifest(options),
    )


def _planner(options: argparse.Namespace) -> Any:
    scripted = LinuxScriptedPlanner() if options.backend == "linux" else ScriptedPlanner()
    mode = getattr(options, "planner", "scripted")
    if mode == "scripted":
        return scripted
    if mode == "orca":
        return OrcaPlanner(
            options.state_dir, command=options.orca_command, model=options.orca_model,
            timeout_s=options.planner_timeout, fallback_to_scripted=options.planner_fallback,
            scripted=scripted, manifest=_manifest(options), backend=options.backend,
        )
    return AgentRuntime(
        options.state_dir, scripted=scripted, manifest=_manifest(options),
        backend=options.backend, timeout_s=options.planner_timeout,
        fallback_to_scripted=options.planner_fallback, initial_backend=mode,
    )


def _planner_timeout(options: argparse.Namespace) -> float:
    if getattr(options, "planner", "scripted") != "scripted":
        return options.planner_timeout + 1
    return PLANNER_TIMEOUT_SECONDS


def _print(value: Any) -> None:
    print(dump_json(value))


def _verify() -> int:
    root = Path(__file__).resolve().parents[1]
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def _run_voice(options: argparse.Namespace, session: Stage0Session) -> dict[str, Any]:
    path = Path(options.wav)
    try:
        size = path.stat().st_size
        if size <= 0 or size > MAX_WAV_BYTES:
            raise VoiceError(f"WAV size must be between 1 and {MAX_WAV_BYTES} bytes", "INVALID_ARGUMENT")
        payload = path.read_bytes()
    except OSError as error:
        return {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": f"cannot read WAV file: {error}", "user_message": user_message_for_error("INVALID_ARGUMENT")}}
    except VoiceError as error:
        return {"ok": False, "error": {"code": error.code, "message": str(error), "user_message": user_message_for_error(error.code)}}
    pipeline = VoicePipeline(session, work_dir=options.state_dir / "voice")
    try:
        return pipeline.run(payload, session_id=options.session_id)
    except VoiceError as error:
        return {"ok": False, "error": {"code": error.code, "message": str(error), "user_message": user_message_for_error(error.code)}}


def main(argv: list[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    if options.command == "verify":
        return _verify()
    if options.command == "doctor":
        from .doctor import format_report, run_doctor

        report = run_doctor(options)
        if options.as_json:
            _print(report)
        else:
            for line in format_report(report):
                print(line)
        return 0 if report["ok"] else 1
    if options.command == "iptv-sync":
        from .iptv_sync import sync_iptv

        output = options.output or (options.iptv_dir / "live.m3u")
        try:
            result = sync_iptv(
                output, source_urls=options.source_url or None,
                max_channels=options.max_channels, timeout=options.timeout,
                workers=options.workers, probe_limit=options.probe_limit,
                max_probe_ms=options.max_probe_ms,
                health_cache=options.cache_path, health_check=options.health_check,
            )
        except ValueError as error:
            result = {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(error)}}
        _print(result)
        return 0 if result.get("ok") else 1
    if options.command == "gaming":
        from .gaming import GamingManager

        manager = GamingManager(state_dir=options.state_dir, kodi_url=options.kodi_url)
        try:
            if options.gaming_action == "status":
                result = manager.status()
            elif options.gaming_action == "launch":
                result = manager.launch(options.game, options.core)
            elif options.gaming_action == "stop":
                result = manager.stop()
            elif options.gaming_action == "input":
                if not options.input_action:
                    raise ValueError("--action is required for 'gaming input'")
                result = manager.input(options.input_action, options.hold_ms, session_id="cli")
            else:
                updates = {}
                for item in options.config_updates:
                    if "=" not in item:
                        raise ValueError(f"--set expects KEY=VALUE, got: {item}")
                    key, value = item.split("=", 1)
                    updates[key.strip()] = value.strip()
                result = manager.update_config(updates) if updates else manager.get_config()
        except ValueError as error:
            result = {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(error)}}
        except TransportError as error:
            result = {"ok": False, "error": {"code": error.code, "message": str(error)}}
        _print(result)
        return 0 if result.get("ok") else 1
    options.state_dir.mkdir(parents=True, exist_ok=True)
    if options.command == "confirm":
        try:
            record = ConfirmationStore(options.state_dir / "confirmations.json").decide(options.confirm_id, options.approve)
            _print({"ok": True, "confirm_id": record["confirm_id"], "status": record["status"], "expires_at": record["expires_at"]})
            return 0
        except ConfirmationError as error:
            _print({"ok": False, "error": {"code": error.code, "message": str(error), "user_message": user_message_for_error(error.code)}})
            return 1

    gateway = _gateway(options)
    try:
        if options.command == "list":
            _print(gateway.manifest.as_dict())
            return 0
        if options.command == "mcp":
            McpServer(gateway, read_only=options.read_only).serve()
            return 0
        if options.command == "mcp-config":
            _print(opencode_mcp_config(options.state_dir, read_only=options.read_only, backend=options.backend))
            return 0
        if options.command == "call":
            try:
                arguments = json.loads(options.args)
                if not isinstance(arguments, dict):
                    raise ValueError("--args must be a JSON object")
            except (json.JSONDecodeError, ValueError) as error:
                _print({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(error), "user_message": user_message_for_error("INVALID_ARGUMENT")}})
                return 1
            tool_name = options.tool or ""
            canonical = {name.replace(".", "_"): name for name in gateway.manifest.names}.get(tool_name, tool_name)
            result = gateway.call(
                canonical, arguments, call_id=options.call_id, session_id=options.session_id,
                trace_id=options.trace_id, actor=options.actor, source=options.source,
            )
            _print(result)
            return 0 if result["ok"] else 1

        if options.command == "web":
            from .web import WebRemote, make_server

            remote = WebRemote(
                gateway, options.state_dir / "audit.jsonl",
                planner=_planner(options), planner_timeout_s=_planner_timeout(options),
            )
            try:
                server = make_server(remote, options.host, options.port)
            except OSError as error:
                _print({"ok": False, "error": {"code": "UNAVAILABLE", "message": str(error)}})
                return 1
            print(f"FreeTV Web Remote: http://{options.host}:{server.server_address[1]}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0

        session = Stage0Session(
            gateway, options.state_dir, planner=_planner(options), planner_timeout_s=_planner_timeout(options),
        )
        try:
            if options.command == "voice":
                result = _run_voice(options, session)
                _print(result)
                return 0 if result["ok"] else 1
            wake_key = getattr(options, "wake_key", None)
            if wake_key:
                gateway.transport.wake(wake_key)
            if options.command == "demo":
                text = "小飞，打开 Kodi 搜流浪地球" if options.backend == "linux" else "小飞，打开 B 站搜流浪地球"
                result = session.run(text, session_id=options.session_id, source="key" if wake_key else "text")
                if result["ok"]:
                    observed = gateway.call(
                        "screen.observe", {"detail": "ui_text", "max_nodes": 40},
                        session_id=result["session_id"], trace_id=result["trace_id"], source="text",
                    )
                    result["results"].append(observed)
                    result["ok"] = observed["ok"]
            else:
                result = session.run(options.text, session_id=options.session_id, source=options.source)
            print(f"TTS/host-log: {result['response']}", file=sys.stderr)
            _print(result)
            return 0 if result["ok"] else 1
        finally:
            session.close()
    except TransportError as error:
        _print({"ok": False, "error": {"code": error.code, "message": str(error), "user_message": user_message_for_error(error.code)}})
        return 1
    finally:
        gateway.close()


if __name__ == "__main__":
    raise SystemExit(main())
