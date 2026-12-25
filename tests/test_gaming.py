from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from freetv import cli
from freetv.gaming import DEFAULT_CONFIG, GamingManager, write_config
from freetv.transport import TransportError
from freetv.web import WebRemote, make_server

ROOT = Path(__file__).resolve().parents[1]


def _fake_retroarch(tmp: Path) -> Path:
    script = tmp / "retroarch-fake"
    script.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'RetroArch - Frontend for libretro'; echo 'Version: 1.18.0'; fi\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _fake_xdotool(tmp: Path) -> Path:
    script = tmp / "xdotool-fake"
    script.write_text("#!/bin/sh\necho \"$@\" >> \"$XDOTOOL_LOG\"\necho 4242\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _manager(tmp: Path, **overrides: object) -> GamingManager:
    values = {
        "state_dir": tmp / "state",
        "kodi_url": "http://127.0.0.1:1/jsonrpc",
        "games_dir": tmp / "games",
        "config_path": tmp / "retroarch.cfg",
        "core_dirs": [tmp / "cores"],
        "retroarch_bin": str(_fake_retroarch(tmp)),
        "xdotool_bin": str(_fake_xdotool(tmp)),
        "launcher": lambda argv, env, log: 4321,
        "alive_fn": lambda pid: pid == 4321,
        "window_probe": lambda: 4242,
    }
    values.update(overrides)
    return GamingManager(**values)


def _install_fixtures(tmp: Path) -> None:
    cores = tmp / "cores"
    cores.mkdir(parents=True, exist_ok=True)
    (cores / "nestopia_libretro.so").write_bytes(b"\x7fELFfake")
    (cores / "mgba_libretro.so").write_bytes(b"\x7fELFfake")
    (cores / "readme.txt").write_text("not a core")
    games = tmp / "games"
    games.mkdir(parents=True, exist_ok=True)
    (games / "freetv-homebrew.nes").write_bytes(b"NES\x1a" + b"\x00" * 100)
    (games / "demo.gba").write_bytes(b"\x00" * 32)
    (games / "notes.txt").write_text("not a rom")


class GamingManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _install_fixtures(self.root)
        self.manager = _manager(self.root)

    def test_scans_cores_and_games_with_core_hints(self) -> None:
        cores = self.manager.cores()
        games = self.manager.games()
        self.assertEqual([core["name"] for core in cores], ["mgba", "nestopia"])
        self.assertTrue(cores[0]["path"].startswith(str(self.root / "cores")))
        self.assertEqual([game["id"] for game in games], ["demo", "freetv-homebrew"])
        self.assertEqual(games[0]["core_hint"], "mgba")
        self.assertEqual(games[1]["core_hint"], "nestopia")
        self.assertFalse(any(game["id"] == "notes" for game in games))

    def test_status_is_tv_when_not_running_and_gaming_with_live_state(self) -> None:
        status = self.manager.status()
        self.assertEqual(status["mode"], "tv")
        self.assertTrue(status["retroarch"]["installed"])
        self.assertEqual(status["retroarch"]["version"], "1.18.0")
        self.assertTrue(status["ok"])
        self.manager.launch()
        status = self.manager.status()
        self.assertEqual(status["mode"], "gaming")
        self.assertEqual(status["running"]["game"], "demo")
        self.assertEqual(status["running"]["core"], "mgba")
        self.assertTrue((self.root / "state" / "gaming-state.json").is_file())

    def test_stale_runtime_state_is_discarded(self) -> None:
        runtime = self.root / "state" / "gaming-state.json"
        runtime.parent.mkdir(parents=True, exist_ok=True)
        runtime.write_text(json.dumps({"pid": 999999, "core": "nestopia", "game": "gone"}))
        self.assertIsNone(self.manager.runtime_state())
        self.assertFalse(runtime.exists())

    def test_launch_builds_retroarch_command_and_records_kodi_yield(self) -> None:
        result = self.manager.launch("freetv-homebrew", "nestopia")
        self.assertTrue(result["ok"])
        self.assertEqual(result["core"], "nestopia")
        self.assertTrue(result["window_ready"])
        self.assertFalse(result["kodi"]["paused"])
        self.assertIn("unavailable", result["kodi"].get("error", "").lower())
        state = json.loads((self.root / "state" / "gaming-state.json").read_text())
        self.assertEqual(
            state["command"],
            [
                str(_fake_retroarch(self.root)), "--config", str(self.root / "retroarch.cfg"),
                "-L", str(self.root / "cores" / "nestopia_libretro.so"),
                str(self.root / "games" / "freetv-homebrew.nes"),
            ],
        )
        self.assertEqual(state["kodi_windows"], [4242])
        self.assertEqual(state["pid"], 4321)

    def test_launch_rejects_unknown_game_and_unknown_core(self) -> None:
        with self.assertRaises(ValueError):
            self.manager.launch("does-not-exist")
        with self.assertRaises(ValueError):
            self.manager.launch("freetv-homebrew", "not-a-core")

    def test_launch_stops_previous_game_first(self) -> None:
        self.manager.launch("demo")
        self.manager.launch("freetv-homebrew", "nestopia")
        state = json.loads((self.root / "state" / "gaming-state.json").read_text())
        self.assertEqual(state["game"], "freetv-homebrew")

    def test_input_sends_udp_system_commands_and_xdotool_keys(self) -> None:
        manager = _manager(self.root, xdotool_bin=str(_fake_xdotool(self.root)))
        os.environ["XDOTOOL_LOG"] = str(self.root / "xdotool-input.log")
        self.addCleanup(os.environ.pop, "XDOTOOL_LOG", None)
        self.manager.launch("freetv-homebrew", "nestopia")
        with mock.patch.object(GamingManager, "_udp_command", return_value=None) as udp:
            result = self.manager.input("pause")
        udp.assert_called_once_with("PAUSE_TOGGLE", 55355)
        self.assertEqual(result["method"], "retroarch-udp")
        result = manager.input("right", hold_ms=50)
        self.assertEqual(result["method"], "xdotool")
        self.assertEqual(result["key"], "right")
        log = Path(os.environ["XDOTOOL_LOG"])
        commands = log.read_text().splitlines()
        self.assertIn("windowfocus 4242", commands)
        self.assertIn("keydown right", commands)
        self.assertIn("keyup right", commands)

    def test_input_rejects_unknown_action_and_requires_running_game(self) -> None:
        with self.assertRaises(TransportError):
            self.manager.input("a")
        self.manager.launch("freetv-homebrew", "nestopia")
        with self.assertRaises(ValueError):
            self.manager.input("warp")

    def test_stop_kills_process_restores_kodi_and_clears_state(self) -> None:
        manager = _manager(self.root, xdotool_bin=str(_fake_xdotool(self.root)))
        os.environ["XDOTOOL_LOG"] = str(self.root / "xdotool-stop.log")
        self.addCleanup(os.environ.pop, "XDOTOOL_LOG", None)
        self.manager.launch("freetv-homebrew", "nestopia")
        runtime = self.root / "state" / "gaming-state.json"
        state = json.loads(runtime.read_text())
        state["kodi_windows"] = [111, 222]
        state["kodi_paused"] = True
        runtime.write_text(json.dumps(state))
        # Simulate graceful UDP exit: after the first QUIT pair the pid dies.
        deaths = {"count": 0}

        def fake_alive(pid: int) -> bool:
            deaths["count"] += 1
            return deaths["count"] <= 2

        with mock.patch.object(manager, "_alive", side_effect=fake_alive), \
            mock.patch.object(GamingManager, "_udp_command", return_value=None) as udp:
            result = manager.stop()
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "tv")
        self.assertTrue(result["stopped"])
        self.assertFalse(runtime.exists())
        commands = Path(os.environ["XDOTOOL_LOG"]).read_text().splitlines()
        self.assertIn("windowmap 111", commands)
        self.assertIn("windowmap 222", commands)
        self.assertEqual(udp.call_count, 2)

    def test_config_roundtrip_validation_and_persist(self) -> None:
        write_config(self.root / "retroarch.cfg", dict(DEFAULT_CONFIG))
        result = self.manager.update_config({
            "video_driver": "sdl2", "video_vsync": True, "video_frame_delay": 3,
            "video_aspect_ratio": "16:9", "network_cmd_port": 55400,
        })
        self.assertTrue(result["ok"])
        summary = self.manager.config_summary()
        self.assertEqual(summary["video_driver"], "sdl2")
        self.assertEqual(summary["video_vsync"], "true")
        self.assertEqual(summary["video_frame_delay"], "3")
        self.assertEqual(summary["video_aspect_ratio"], "16:9")
        self.assertEqual(summary["network_cmd_port"], "55400")
        # unrelated managed defaults are preserved in the file
        raw = (self.root / "retroarch.cfg").read_text()
        self.assertIn('input_player1_start = "return"', raw)
        self.assertIn('config_save_on_exit = "false"', raw)
        with self.assertRaises(ValueError):
            self.manager.update_config({"not_a_key": "x"})
        with self.assertRaises(ValueError):
            self.manager.update_config({"video_driver": "wayland"})
        with self.assertRaises(ValueError):
            self.manager.update_config({"video_frame_delay": 99})
        with self.assertRaises(ValueError):
            self.manager.update_config({})

    def test_default_config_uses_verified_headless_tuning(self) -> None:
        self.assertEqual(DEFAULT_CONFIG["video_driver"], "gl")
        self.assertEqual(DEFAULT_CONFIG["video_fullscreen"], "true")
        self.assertEqual(DEFAULT_CONFIG["network_cmd_enable"], "true")
        write_config(self.root / "retroarch.cfg", {})
        summary = self.manager.config_summary()
        self.assertEqual(summary["video_driver"], "gl")
        self.assertEqual(summary["video_vsync"], "false")


class GamingWebApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _install_fixtures(self.root)
        self.state = self.root / "webstate"
        self.state.mkdir(parents=True, exist_ok=True)
        self.gateway = mock.MagicMock()
        self.gateway.transport = mock.MagicMock()
        self.gateway.transport.kodi_url = "http://127.0.0.1:1/jsonrpc"
        self.manager = _manager(self.root, state_dir=self.state)
        self.remote = WebRemote(self.gateway, self.state / "audit.jsonl", gaming=self.manager)
        self.server = make_server(self.remote, "127.0.0.1", 0)
        threading = __import__("threading")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def _request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
        body = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(  # noqa: S310
            f"http://127.0.0.1:{self.port}{path}", data=body,
            headers={"Content-Type": "application/json"}, method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_status_launch_input_stop_and_config_endpoints(self) -> None:
        status, payload = self._request("GET", "/api/gaming/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "tv")
        self.assertEqual([game["id"] for game in payload["games"]], ["demo", "freetv-homebrew"])

        status, launched = self._request("POST", "/api/gaming/launch", {"game": "freetv-homebrew", "core": "nestopia"})
        self.assertEqual(status, 200)
        self.assertTrue(launched["ok"])
        self.assertEqual(launched["mode"], "gaming")

        status, stopped = self._request("POST", "/api/gaming/stop", {})
        self.assertEqual(status, 200)
        self.assertTrue(stopped["ok"])
        self.assertEqual(stopped["mode"], "tv")

        status, payload = self._request("POST", "/api/gaming/input", {"action": "pause"})
        self.assertEqual(status, 503)
        self.assertEqual(payload["error"]["code"], "UNAVAILABLE")

        status, config = self._request("POST", "/api/gaming/config", {"updates": {"video_vsync": "true"}})
        self.assertEqual(status, 200)
        self.assertTrue(config["ok"])
        self.assertEqual(config["updated"], {"video_vsync": "true"})
        status, config = self._request("POST", "/api/gaming/config", {})
        self.assertEqual(status, 200)
        self.assertIn("video_driver", config["config"])

        status, payload = self._request("POST", "/api/gaming/launch", {"game": "missing-game"})
        self.assertEqual(status, 400)
        status, payload = self._request("POST", "/api/gaming/launch", {"game": "x" * 300})
        self.assertEqual(status, 400)

    def test_gaming_input_endpoint_forwards_actions(self) -> None:
        self._request("POST", "/api/gaming/launch", {"game": "demo"})
        with mock.patch.object(GamingManager, "_udp_command", return_value=None) as udp:
            status, result = self._request("POST", "/api/gaming/input", {"action": "menu", "hold_ms": 60})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        udp.assert_called_once()
        status, bad = self._request("POST", "/api/gaming/input", {"action": "warp"})
        self.assertEqual(status, 400)


class GamingHtmlTests(unittest.TestCase):
    def test_web_html_contains_gaming_entry(self) -> None:
        html = (ROOT / "freetv" / "web.html").read_text(encoding="utf-8")
        assets = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "freetv" / "static").glob("*.js"))
        combined = html + assets
        for needle in ("游戏模式", "/api/gaming/status", "/api/gaming/launch", "/api/gaming/stop", "/api/gaming/input", "/api/gaming/config", "返回电视"):
            self.assertIn(needle, combined)


class GamingCliTests(unittest.TestCase):
    def test_cli_gaming_status_and_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            cfg = Path(tmp) / "retroarch.cfg"
            with mock.patch.dict(os.environ, {"FREETV_RETROARCH_CONFIG": str(cfg), "FREETV_GAMES_DIR": str(Path(tmp) / "games"), "FREETV_LIBRETRO_DIR": str(Path(tmp) / "cores")}):
                code = cli.main(["--state-dir", str(state), "--backend", "linux", "gaming", "status"])
                self.assertEqual(code, 0)
                code = cli.main([
                    "--state-dir", str(state), "--backend", "linux",
                    "gaming", "config", "--set", "video_vsync=true",
                ])
            self.assertEqual(code, 0)
            raw = cfg.read_text()
            self.assertIn('video_vsync = "true"', raw)

    def test_cli_gaming_rejects_bad_set_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "retroarch.cfg"
            with mock.patch.dict(os.environ, {"FREETV_RETROARCH_CONFIG": str(cfg)}):
                code = cli.main([
                    "--state-dir", str(tmp), "--backend", "linux",
                    "gaming", "config", "--set", "bogus",
                ])
            self.assertEqual(code, 1)


class HomebrewRomTests(unittest.TestCase):
    def test_generated_rom_is_valid_iines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rom.nes"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "make-homebrew-rom.py"), str(out)],
                capture_output=True, text=True, timeout=30, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rom = out.read_bytes()
            self.assertEqual(len(rom), 16 + 16384 + 8192)
            self.assertEqual(rom[:4], b"NES\x1a")
            self.assertEqual(rom[4], 1)  # 16 KiB PRG
            self.assertEqual(rom[5], 1)  # 8 KiB CHR
            self.assertEqual(rom[6] >> 4, 0)  # mapper 0 (low nibble is mirroring)
            prg = rom[16 : 16 + 16384]
            # reset vector points into the PRG window at $8000
            reset = prg[0x3FFC] | (prg[0x3FFD] << 8)
            self.assertGreaterEqual(reset, 0x8000)
            self.assertLess(reset, 0xC000)


if __name__ == "__main__":
    unittest.main()
