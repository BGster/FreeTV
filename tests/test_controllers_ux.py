from __future__ import annotations

import http.client
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from freetv.audit import AuditLog
from freetv.gaming import GamingManager, normalize_action
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class ConsoleAssetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (ROOT / "freetv" / "web.html").read_text(encoding="utf-8")
        self.css = (ROOT / "freetv" / "static" / "console.css").read_text(encoding="utf-8")
        self.console_js = (ROOT / "freetv" / "static" / "console.js").read_text(encoding="utf-8")
        self.remote_js = (ROOT / "freetv" / "static" / "remote-g9n9n.js").read_text(encoding="utf-8")
        self.gamepad_js = (ROOT / "freetv" / "static" / "gamepad-ux.js").read_text(encoding="utf-8")
        self.all = self.html + self.css + self.console_js + self.remote_js + self.gamepad_js

    def test_html_links_externalized_assets(self) -> None:
        self.assertIn('/static/console.css', self.html)
        for name in ("console.js", "remote-g9n9n.js", "gamepad-ux.js"):
            self.assertIn(f"/static/{name}", self.html)
        self.assertNotIn("<style>", self.html)
        self.assertLess(len(self.html.splitlines()), 400)

    def test_g9n9n_remote_markup_and_interactions(self) -> None:
        for marker in (
            'class="g9n9n-body"', 'class="dpad-ring"', 'class="ring-ok"',
            'data-remote="up"', 'data-remote="down"', 'data-remote="left"', 'data-remote="right"',
            'data-remote="select"', 'data-remote="back"', 'data-remote="home"', 'data-remote="mute"',
            'data-remote="play_pause"', 'data-remote="stop"', 'data-remote="info"',
            'data-remote="context_menu"', 'id="assistantKey"', 'id="muteKey"',
            'class="volume-rocker"', 'id="volumeUp"', 'id="volumeDown"',
            'id="powerBtn"', 'id="inputBtn"', 'id="quickIptv"', 'id="quickJellyfin"',
            'id="quickGaming"', 'id="volumeLevel"',
        ):
            self.assertIn(marker, self.html)
        self.assertIn(".volume-rocker", self.css)
        self.assertIn("/api/volume", self.console_js)
        self.assertIn("pointermove", self.remote_js)

    def test_three_gamepad_layouts_defined_with_consistent_mappings(self) -> None:
        for marker in (
            'id="gamepadShell"', 'data-layout="xbox"', 'data-layout="switch"',
            'data-layout="playstation"', 'id="keyboardGameToggle"',
            'id="keyHintToggle"', 'id="keyHintOverlay"', 'id="gamepadDetected"',
            'id="padLeftStick"', 'id="padRightStick"', 'id="padShoulders"',
            'id="padDpad"', 'id="padCenter"', 'id="padFaces"', 'id="padUtilities"',
        ):
            self.assertIn(marker, self.html)
        # Layout table structure for all three controllers.
        self.assertIn('name: "Xbox"', self.gamepad_js)
        self.assertIn('name: "Nintendo Switch"', self.gamepad_js)
        self.assertIn('name: "PlayStation"', self.gamepad_js)
        for label in ('"LB"', '"RB"', '"LT"', '"RT"', '"L"', '"R"', '"ZL"', '"ZR"',
                      '"L1"', '"R1"', '"L2"', '"R2"', '"View"', '"Touchpad"',
                      '"Options"', '"Create"', '"Capture"', '"✕"', '"○"', '"□"', '"△"'):
            self.assertIn(label, self.gamepad_js)
        # Switch swaps A/B and X/Y physical positions relative to Xbox.
        self.assertIn('switch: ["b", "a", "y", "x"]', self.gamepad_js)
        self.assertIn('xbox: ["a", "b", "x", "y"]', self.gamepad_js)
        self.assertIn('playstation: ["a", "b", "x", "y"]', self.gamepad_js)
        # Gamepad API + keyboard passthrough + localStorage persistence.
        self.assertIn("navigator.getGamepads", self.gamepad_js)
        self.assertIn("已检测到实体手柄", self.gamepad_js)
        self.assertIn("freetv.gamepad.layout", self.gamepad_js)
        self.assertIn('"/api/gaming/input"', self.console_js)
        for key in ("ArrowUp", "Backspace", "Enter", "j:", "k:"):
            self.assertIn(key, self.gamepad_js)

    def test_layout_face_actions_match_labels(self) -> None:
        # Every face button in every layout carries a logical action a/b/x/y.
        faces = re.findall(
            r'\{ action: "([abxy])", label: "([^"]+)", pos: "(\w+)", color: "(\w+)" \}',
            self.gamepad_js,
        )
        self.assertEqual(len(faces), 12)
        for action, _label, _pos, _color in faces:
            self.assertIn(action, {"a", "b", "x", "y"})
        switch_block = self.gamepad_js.split("switch: {", 1)[1].split("playstation: {", 1)[0]
        self.assertIn('{ action: "a", label: "A", pos: "east"', switch_block)
        self.assertIn('{ action: "b", label: "B", pos: "south"', switch_block)
        xbox_block = self.gamepad_js.split("xbox: {", 1)[1].split("switch: {", 1)[0]
        self.assertIn('{ action: "a", label: "A", pos: "south"', xbox_block)
        self.assertIn('{ action: "b", label: "B", pos: "east"', xbox_block)


class StaticAndVolumeApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-controllers-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.kodi = FakeKodiServer()
        self.addCleanup(self.kodi.close)
        media = root / "media"
        media.mkdir()
        state = root / "state"
        self.transport = LinuxDeviceTransport(self.kodi.url, media_dirs=[media])
        gateway = ToolGateway(
            self.transport, state, audit=AuditLog(state / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv/manifest.linux.json"),
        )
        self.manager = mock.MagicMock(spec=GamingManager)
        self.manager.status.return_value = {"ok": True, "mode": "tv", "games": [], "cores": []}
        self.inputs: list[tuple[object, object, object]] = []

        def fake_input(action, hold_ms=120, session_id="web"):
            normalized = [normalize_action(item) for item in action] if isinstance(action, list) else normalize_action(action)
            self.inputs.append((normalized, hold_ms, session_id))
            if isinstance(normalized, list):
                return {
                    "ok": True,
                    "actions": normalized,
                    "results": [{"ok": True, "action": item, "method": "xtest"} for item in normalized],
                    "method": "batch",
                }
            return {"ok": True, "action": normalized, "method": "xtest"}

        self.manager.input.side_effect = fake_input
        self.remote = WebRemote(gateway, state / "audit.jsonl", gaming=self.manager)
        self.server = make_server(self.remote, "127.0.0.1", 0)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict[str, str], bytes]:
        body = json.dumps(payload).encode() if payload is not None else None
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            headers = {"Content-Type": "application/json"} if body else {}
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_static_assets_served_with_content_type(self) -> None:
        for name, expected in (
            ("console.css", "text/css"),
            ("console.js", "application/javascript"),
            ("remote-g9n9n.js", "application/javascript"),
            ("gamepad-ux.js", "application/javascript"),
        ):
            status, headers, body = self.request("GET", f"/static/{name}")
            self.assertEqual(status, 200, name)
            self.assertIn(expected, headers.get("Content-Type", ""))
            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
            self.assertGreater(len(body), 100)

    def test_static_route_rejects_path_traversal(self) -> None:
        for path in (
            "/static/..%2Fweb.py", "/static/%2e%2e/web.py", "/static/subdir/x.js",
            "/static/%2Fetc%2Fpasswd", "/static/.hidden", "/static/", "/static/..%5Cweb.py",
        ):
            status, _headers, _body = self.request("GET", path)
            self.assertEqual(status, 400, path)
        status, _headers, _body = self.request("GET", "/static/does-not-exist.js")
        self.assertEqual(status, 404)

    def test_volume_delta_and_absolute_endpoints(self) -> None:
        status, _headers, body = self.request("POST", "/api/volume", {"volume": 40, "session_id": "ux"})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["volume"], 40)
        self.assertEqual(payload["action"], "volume")
        status, _headers, body = self.request("POST", "/api/volume", {"delta": 5, "session_id": "ux"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["volume"], 45)
        status, _headers, body = self.request("POST", "/api/volume", {"direction": "down", "step": 7, "session_id": "ux"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["volume"], 38)
        status, _headers, body = self.request("POST", "/api/volume", {"delta": 200})
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

    def test_remote_endpoint_still_handles_g9n9n_keys(self) -> None:
        for action in ("up", "select", "back", "home", "mute", "play_pause", "stop", "info", "context_menu"):
            status, _headers, body = self.request("POST", "/api/remote", {"action": action, "session_id": "ux"})
            self.assertEqual(status, 200, action)
            self.assertTrue(json.loads(body)["ok"], action)

    def test_gaming_input_accepts_layout_aliases_and_action_lists(self) -> None:
        for alias, expected in (
            ("l2", "l2"), ("r2", "r2"), ("l3", "l3"), ("r3", "r3"),
            ("home", "home"), ("fastForward", "fast_forward"), ("rewind", "rewind"),
            ("saveState", "save_state"), ("loadState", "load_state"),
            ("zl", "l2"), ("zr", "r2"), ("l1", "l"), ("r1", "r"),
        ):
            status, _headers, body = self.request(
                "POST", "/api/gaming/input", {"action": alias, "hold_ms": 90, "session_id": "ux"}
            )
            self.assertEqual(status, 200, alias)
            payload = json.loads(body)
            self.assertTrue(payload["ok"], alias)
            self.assertEqual(payload["action"], expected, alias)
        status, _headers, body = self.request(
            "POST", "/api/gaming/input",
            {"action": ["fastForward", "saveState", "l2"], "hold_ms": 80, "session_id": "ux"},
        )
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["method"], "batch")
        self.assertEqual(payload["actions"], ["fast_forward", "save_state", "l2"])
        self.assertEqual(len(payload["results"]), 3)
        last_actions, _hold, session = self.inputs[-1]
        self.assertEqual(last_actions, ["fast_forward", "save_state", "l2"])
        self.assertEqual(session, "ux")


if __name__ == "__main__":
    unittest.main()
