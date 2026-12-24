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
from .audit import AuditLog
from .confirmations import ConfirmationError, ConfirmationStore
from .gateway import ToolGateway
from .linux import LinuxDeviceTransport
from .linux_planner import LinuxScriptedPlanner
from .mcp import McpServer
from .manifest import ToolManifest
from .planner import ScriptedPlanner
from .session import Stage0Session
from .transport import DeviceTransport, FakeDeviceTransport, TransportError
from .util import dump_json


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="freetv-tool", description="FreeTV Stage 0 offline five-tool runtime")
    parser.add_argument("--state-dir", type=Path, default=Path(".freetv"), help="local audit, confirmation and mock state")
    parser.add_argument("--backend", choices=["fake", "adb", "linux"], default="fake")
    parser.add_argument("--serial", help="optional ADB device serial")
    parser.add_argument("--kodi-url", default=os.environ.get("FREETV_KODI_URL", "http://127.0.0.1:8080/jsonrpc"))
    parser.add_argument("--media-dir", type=Path, default=Path(os.environ.get("FREETV_MEDIA_DIR", "/var/lib/freetv/media")))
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

    run = commands.add_parser("run", help="run one scripted Planner turn and exit")
    run.add_argument("--text", required=True)
    run.add_argument("--session-id")
    run.add_argument("--source", choices=["text", "key", "voice"], default="text")
    run.add_argument("--wake-key", choices=["wakeup", "dpad_center", "enter"], help="inject one key before planning")

    demo = commands.add_parser("demo", help="run the canonical 流浪地球 chain, then observe text state")
    demo.add_argument("--session-id")
    demo.add_argument("--wake-key", choices=["wakeup", "dpad_center", "enter"])

    web = commands.add_parser("web", help="serve the minimal Linux TV Web Remote and AI assistant")
    web.add_argument("--host", default=os.environ.get("FREETV_WEB_HOST", "127.0.0.1"))
    web.add_argument("--port", type=int, default=int(os.environ.get("FREETV_WEB_PORT", "8090")))

    commands.add_parser("mcp", help="serve MCP JSON-RPC on stdio until EOF")
    commands.add_parser("verify", help="run the complete offline acceptance suite")
    return parser


def _transport(options: argparse.Namespace) -> DeviceTransport:
    if options.backend == "adb":
        return AdbIntentTransport(serial=options.serial)
    if options.backend == "linux":
        return LinuxDeviceTransport(options.kodi_url, options.media_dir)
    return FakeDeviceTransport(options.state_dir)


def _gateway(options: argparse.Namespace) -> ToolGateway:
    manifest = ToolManifest(Path(__file__).with_name("manifest.linux.json")) if options.backend == "linux" else ToolManifest()
    return ToolGateway(
        _transport(options), options.state_dir, audit=AuditLog(options.state_dir / "audit.jsonl"), manifest=manifest,
    )


def _print(value: Any) -> None:
    print(dump_json(value))


def _verify() -> int:
    root = Path(__file__).resolve().parents[1]
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def main(argv: list[str] | None = None) -> int:
    options = _parser().parse_args(argv)
    if options.command == "verify":
        return _verify()
    options.state_dir.mkdir(parents=True, exist_ok=True)
    if options.command == "confirm":
        try:
            record = ConfirmationStore(options.state_dir / "confirmations.json").decide(options.confirm_id, options.approve)
            _print({"ok": True, "confirm_id": record["confirm_id"], "status": record["status"], "expires_at": record["expires_at"]})
            return 0
        except ConfirmationError as error:
            _print({"ok": False, "error": {"code": error.code, "message": str(error)}})
            return 1

    gateway = _gateway(options)
    try:
        if options.command == "list":
            _print(gateway.manifest.as_dict())
            return 0
        if options.command == "mcp":
            McpServer(gateway).serve()
            return 0
        if options.command == "call":
            try:
                arguments = json.loads(options.args)
                if not isinstance(arguments, dict):
                    raise ValueError("--args must be a JSON object")
            except (json.JSONDecodeError, ValueError) as error:
                _print({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(error)}})
                return 1
            canonical = {name.replace(".", "_"): name for name in gateway.manifest.names}.get(options.tool, options.tool)
            result = gateway.call(
                canonical, arguments, call_id=options.call_id, session_id=options.session_id,
                trace_id=options.trace_id, actor=options.actor, source=options.source,
            )
            _print(result)
            return 0 if result["ok"] else 1

        if options.command == "web":
            from .web import WebRemote, make_server

            remote = WebRemote(gateway, options.state_dir / "audit.jsonl")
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

        planner = LinuxScriptedPlanner() if options.backend == "linux" else ScriptedPlanner()
        session = Stage0Session(gateway, options.state_dir, planner=planner)
        try:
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
        _print({"ok": False, "error": {"code": error.code, "message": str(error)}})
        return 1
    finally:
        gateway.close()


if __name__ == "__main__":
    raise SystemExit(main())
