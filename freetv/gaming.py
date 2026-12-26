"""RetroArch gaming mode for the Linux TV runtime (launch/stop, input, config).

RetroArch shares the Kodi Xvfb ``:99`` display: entering gaming mode pauses
Kodi playback, unmaps the Kodi window and runs RetroArch fullscreen on the
same display, so the noVNC main screen shows the real game; exiting stops
RetroArch gracefully and remaps/resumes Kodi. Only allow-listed games
(`/var/lib/freetv/games`) and installed libretro cores are launchable.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from .rom_library import RomLibrary
from .transport import TransportError

DEFAULT_GAMES_DIR = Path("/var/lib/freetv/games")
DEFAULT_CONFIG_PATH = Path("/var/lib/freetv/.config/retroarch/retroarch.cfg")
DEFAULT_DISPLAY = "99"
DEFAULT_XAUTHORITY = Path("/var/lib/freetv/state/Xauthority")
DEFAULT_KODI_URL = "http://127.0.0.1:8080/jsonrpc"
DEFAULT_NETWORK_CMD_PORT = 55355
CORE_SUFFIX = "_libretro.so"
RUNTIME_FILE = "gaming-state.json"
LOG_FILE = "gaming-retroarch.log"

ROM_SUFFIXES = {
    ".nes",
    ".fds",
    ".gb",
    ".gbc",
    ".gba",
    ".sfc",
    ".smc",
    ".gen",
    ".md",
    ".sms",
    ".zip",
    ".7z",
}
ROM_CORE_HINTS = {
    ".nes": "nestopia",
    ".fds": "nestopia",
    ".gb": "gambatte",
    ".gbc": "gambatte",
    ".gba": "mgba",
    ".sfc": "snes9x",
    ".smc": "snes9x",
    ".gen": "genesisplusgx",
    ".md": "genesisplusgx",
    ".sms": "genesisplusgx",
}

# Gamepad actions injected through XTEST (xdotool); values are RetroArch key
# names as written into retroarch.cfg (lowercase; "return" for Enter).
DEFAULT_KEYBINDINGS = {
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "a": "x",
    "b": "z",
    "x": "s",
    "y": "a",
    "l": "q",
    "r": "w",
    "l2": "1",
    "r2": "3",
    "l3": "2",
    "r3": "4",
    "start": "return",
    "select": "backspace",
}
DEFAULT_REWIND_KEY = "r"

# System-level actions sent over the RetroArch UDP network-command port.
UDP_COMMANDS = {
    "pause": "PAUSE_TOGGLE",
    "menu": "MENU_TOGGLE",
    "home": "MENU_TOGGLE",
    "reset": "RESET",
    "save_state": "SAVE_STATE",
    "load_state": "LOAD_STATE",
    "fast_forward": "FAST_FORWARD",
    "state_slot_plus": "STATE_SLOT_PLUS",
    "state_slot_minus": "STATE_SLOT_MINUS",
    "audio_mute": "AUDIO_MUTE",
    "screenshot": "SCREENSHOT",
}

# Config keys the web/CLI layer may read or persist, with value validation.
CONFIG_WHITELIST: dict[str, Callable[[Any], str | None]] = {
    "video_driver": lambda v: v if v in {"gl", "sdl2", "vulkan"} else None,
    "video_fullscreen": lambda v: _as_bool(v),
    "video_vsync": lambda v: _as_bool(v),
    "video_smooth": lambda v: _as_bool(v),
    "video_threaded": lambda v: _as_bool(v),
    "video_scale_integer": lambda v: _as_bool(v),
    "video_aspect_ratio": lambda v: (
        v if v in {"4:3", "16:9", "1.3333", "1.7778", "0"} else None
    ),
    "video_rotation": lambda v: (
        str(int(v))
        if str(v).strip().lstrip("-").isdigit() and int(v) in {0, 1, 2, 3}
        else None
    ),
    "video_frame_delay": lambda v: str(int(v)) if 0 <= int(v) <= 30 else None,
    "video_refresh_rate": lambda v: (
        str(round(float(v), 6)) if 10 <= float(v) <= 1000 else None
    ),
    "audio_driver": lambda v: v if v in {"alsa", "sdl2", "pulse", "null"} else None,
    "audio_latency": lambda v: str(int(v)) if 0 <= int(v) <= 512 else None,
    "audio_sync": lambda v: _as_bool(v),
    "fastforward_ratio": lambda v: (
        str(round(float(v), 6)) if float(v) == 0 or 1 <= float(v) <= 10 else None
    ),
    "rewind_enable": lambda v: _as_bool(v),
    "network_cmd_enable": lambda v: _as_bool(v),
    "network_cmd_port": lambda v: str(int(v)) if 1024 <= int(v) <= 65535 else None,
}

# Layout-independent aliases so physical controllers (Xbox/Switch/PS) and
# camelCase callers reach the same logical RetroArch action.
ACTION_ALIASES = {
    "fastforward": "fast_forward",
    "ff": "fast_forward",
    "fast_forward_hold": "fast_forward",
    "savestate": "save_state",
    "save": "save_state",
    "loadstate": "load_state",
    "load": "load_state",
    "menu_toggle": "menu",
    "menutoggle": "menu",
    "guide": "menu",
    "xbox_home": "menu",
    "ps_home": "menu",
    "pause_toggle": "pause",
    "resume": "pause",
    "stateslotplus": "state_slot_plus",
    "stateslotminus": "state_slot_minus",
    "audiomute": "audio_mute",
    "mute": "audio_mute",
    "lb": "l",
    "l1": "l",
    "rb": "r",
    "r1": "r",
    "lt": "l2",
    "zl": "l2",
    "rt": "r2",
    "zr": "r2",
    "l3_click": "l3",
    "r3_click": "r3",
    "confirm": "a",
    "ok": "a",
    "cancel": "b",
    "back": "select",
    "dpad_up": "up",
    "dpad_down": "down",
    "dpad_left": "left",
    "dpad_right": "right",
    "rewind_toggle": "rewind",
}
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
MAX_ACTIONS = 8

_BOOL_TRUE = {"true", "1", "yes", "on"}
_BOOL_FALSE = {"false", "0", "no", "off"}


def _as_bool(value: Any) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip().lower()
    if text in _BOOL_TRUE:
        return "true"
    if text in _BOOL_FALSE:
        return "false"
    return None


def normalize_action(raw: str) -> str:
    text = _CAMEL_RE.sub("_", raw.strip())
    text = re.sub(r"[\s-]+", "_", text).lower()
    return ACTION_ALIASES.get(text, text)


DEFAULT_CONFIG: dict[str, str] = {
    "config_save_on_exit": "false",
    "video_driver": "gl",
    "video_fullscreen": "true",
    "video_vsync": "false",
    "video_smooth": "false",
    "video_threaded": "true",
    "video_scale_integer": "false",
    "video_frame_delay": "0",
    "audio_driver": "alsa",
    "audio_latency": "128",
    "audio_sync": "false",
    "fastforward_ratio": "0",
    "rewind_enable": "false",
    "input_rewind": DEFAULT_REWIND_KEY,
    "network_cmd_enable": "true",
    "network_cmd_port": str(DEFAULT_NETWORK_CMD_PORT),
}
for _action, _key in DEFAULT_KEYBINDINGS.items():
    DEFAULT_CONFIG[f"input_player1_{_action}"] = _key


def _parse_config(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def write_config(path: Path, updates: dict[str, str]) -> None:
    """Persist `updates` into `path`, preserving unrelated lines (atomic)."""
    lines: list[str] = []
    seen: set[str] = set()
    if path.is_file():
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = raw.strip()
            key = (
                stripped.split("=", 1)[0].strip()
                if "=" in stripped and not stripped.startswith("#")
                else None
            )
            if key in updates:
                lines.append(f'{key} = "{updates[key]}"')
                seen.add(key)
                continue
            lines.append(raw)
    for key, value in updates.items():
        if key not in seen:
            lines.append(f'{key} = "{value}"')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class GamingManager:
    """Owns the RetroArch process, the TV<->gaming mode switch and its config."""

    def __init__(
        self,
        *,
        state_dir: Path | None,
        kodi_url: str = DEFAULT_KODI_URL,
        games_dir: Path | None = None,
        config_path: Path | None = None,
        core_dirs: Sequence[Path] | None = None,
        display: str | None = None,
        xauthority: Path | None = None,
        home: Path | None = None,
        retroarch_bin: str | None = None,
        xdotool_bin: str | None = None,
        launcher: Callable[[list[str], dict[str, str], Path], int] | None = None,
        alive_fn: Callable[[int], bool] | None = None,
        window_probe: Callable[[], int | None] | None = None,
    ) -> None:
        self.state_dir = Path(state_dir) if state_dir is not None else None
        self.kodi_url = kodi_url
        self.games_dir = Path(
            games_dir or os.environ.get("FREETV_GAMES_DIR") or DEFAULT_GAMES_DIR
        )
        self.config_path = Path(
            config_path
            or os.environ.get("FREETV_RETROARCH_CONFIG")
            or DEFAULT_CONFIG_PATH
        )
        self.display = str(
            display or os.environ.get("FREETV_KODI_DISPLAY") or DEFAULT_DISPLAY
        )
        self.xauthority = Path(
            xauthority or os.environ.get("FREETV_XAUTHORITY") or DEFAULT_XAUTHORITY
        )
        self.home = Path(
            home or os.environ.get("FREETV_GAMING_HOME") or "/var/lib/freetv"
        )
        self.retroarch_bin = (
            retroarch_bin or os.environ.get("FREETV_RETROARCH_BIN") or "retroarch"
        )
        self.xdotool_bin = (
            xdotool_bin or os.environ.get("FREETV_XDOTOOL_BIN") or "xdotool"
        )
        self._launcher = launcher or self._spawn
        self._alive = alive_fn or self._pid_alive
        self._window_probe = window_probe or self.retroarch_window
        self._lock_freeze = False
        if core_dirs is not None:
            self._core_dirs = [Path(item) for item in core_dirs]
        else:
            env_dirs = os.environ.get("FREETV_LIBRETRO_DIR", "")
            self._core_dirs = [
                Path(item) for item in env_dirs.split(os.pathsep) if item.strip()
            ]
        self.runtime_path = (
            self.state_dir / RUNTIME_FILE if self.state_dir is not None else None
        )
        self.log_path = (
            self.state_dir / LOG_FILE
            if self.state_dir is not None
            else Path("/dev/null")
        )

    # ---------- discovery ----------

    def installed(self) -> bool:
        return (
            shutil.which(self.retroarch_bin) is not None
            or os.path.sep in self.retroarch_bin
            and Path(self.retroarch_bin).exists()
        )

    def version(self) -> str:
        binary = shutil.which(self.retroarch_bin) or (
            self.retroarch_bin if os.path.sep in self.retroarch_bin else None
        )
        if not binary:
            return ""
        try:
            result = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        for line in (result.stdout or "").splitlines():
            line = line.strip()
            if line.startswith("Version:"):
                return line.split("Version:", 1)[1].strip()
        return (
            (result.stdout or "").strip().splitlines()[:1][0]
            if (result.stdout or "").strip()
            else ""
        )

    def core_search_dirs(self) -> list[Path]:
        if self._core_dirs:
            return list(self._core_dirs)
        found: list[Path] = []
        for pattern in (
            "/usr/lib/*/libretro",
            "/usr/lib/libretro",
            "/usr/local/lib/libretro",
        ):
            found.extend(
                Path(item) for item in sorted(glob.glob(pattern)) if Path(item).is_dir()
            )
        self._core_dirs = found
        return found

    def cores(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for directory in self.core_search_dirs():
            if directory.is_symlink() or not directory.is_dir():
                continue
            for path in sorted(directory.glob(f"*{CORE_SUFFIX}")):
                name = path.name[: -len(CORE_SUFFIX)]
                if name in seen:
                    continue
                seen.add(name)
                result.append({"name": name, "path": str(path)})
        return result

    def games(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        root = self.games_dir
        if root.is_symlink() or not root.is_dir():
            return result
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(
                name for name in dirs if not (Path(current) / name).is_symlink()
            )
            for name in sorted(files):
                path = Path(current) / name
                if path.is_symlink() or path.suffix.lower() not in ROM_SUFFIXES:
                    continue
                hint = ROM_CORE_HINTS.get(path.suffix.lower(), "")
                result.append(
                    {
                        "id": path.stem,
                        "title": path.stem,
                        "path": str(path),
                        "core_hint": hint,
                        "builtin": False,
                    }
                )
        return result

    def rom_library(self) -> RomLibrary:
        """Access the safe ROM catalogue / save-state manager for this games dir."""
        return RomLibrary(self.games_dir)

    def roms(self) -> list[dict[str, Any]]:
        """Whitelisted ROMs with libretro core hints and SHA256 digests."""
        return self.rom_library().scan_roms()

    def save_groups(self) -> list[dict[str, Any]]:
        """RetroArch save states / SRAM grouped by game."""
        return self.rom_library().list_saves()

    # ---------- process / runtime state ----------

    def runtime_state(self) -> dict[str, Any] | None:
        if self.runtime_path is None or not self.runtime_path.is_file():
            return None
        try:
            state = json.loads(self.runtime_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(state, dict):
            return None
        pid = state.get("pid")
        if not isinstance(pid, int) or not self._alive(pid):
            self._clear_runtime()
            return None
        return state

    def _pid_alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def _clear_runtime(self) -> None:
        if self.runtime_path is None:
            return
        with suppress(OSError):
            self.runtime_path.unlink()

    def is_running(self) -> bool:
        return self.runtime_state() is not None

    def _spawn(self, argv: list[str], env: dict[str, str], log_path: Path) -> int:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(log_path, "ab", buffering=0) as log:
                process = subprocess.Popen(  # noqa: S603
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    env=env,
                    start_new_session=True,
                )
        except OSError as error:
            raise TransportError(
                f"cannot launch RetroArch: {error}", "UNAVAILABLE"
            ) from error
        return process.pid

    def _display_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "DISPLAY": f":{self.display}",
                "XAUTHORITY": str(self.xauthority),
                "HOME": str(self.home),
                "LIBGL_ALWAYS_SOFTWARE": "1",
            }
        )
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        return env

    def _xdotool(self, *args: str, timeout: float = 5.0) -> str:
        binary = shutil.which(self.xdotool_bin) or (
            self.xdotool_bin if os.path.sep in self.xdotool_bin else None
        )
        if not binary:
            raise TransportError("xdotool is not installed", "UNAVAILABLE")
        result = subprocess.run(  # noqa: S603
            [binary, *args],
            env=self._display_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0:
            raise TransportError(
                f"xdotool {' '.join(args[:2])} failed: {(result.stderr or '').strip()}",
                "UNAVAILABLE",
            )
        return (result.stdout or "").strip()

    def retroarch_window(self) -> int | None:
        binary = shutil.which(self.xdotool_bin)
        if not binary:
            return None
        try:
            output = self._xdotool("search", "--onlyvisible", "--class", "retroarch")
        except TransportError:
            return None
        ids = [int(item) for item in output.split() if item.isdigit()]
        return ids[-1] if ids else None

    def _wait_for_window(self, pid: int, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._alive(pid):
                tail = ""
                if self.log_path.is_file():
                    tail = "\n".join(
                        self.log_path.read_text(
                            encoding="utf-8", errors="replace"
                        ).splitlines()[-5:]
                    )
                raise TransportError(
                    f"RetroArch exited during startup: {tail or 'see log'}",
                    "UNAVAILABLE",
                )
            if self._window_probe() is not None:
                return True
            time.sleep(0.25)
        return False

    # ---------- Kodi yield ----------

    def _kodi_rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        import json as _json
        import urllib.error
        import urllib.request

        body = _json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        ).encode()
        request = urllib.request.Request(  # noqa: S310
            self.kodi_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:  # noqa: S310
                payload = _json.loads(response.read())
        except (OSError, ValueError, urllib.error.URLError) as error:
            raise TransportError(
                f"Kodi JSON-RPC unavailable: {error}", "UNAVAILABLE"
            ) from error
        if "error" in payload:
            raise TransportError(
                f"Kodi JSON-RPC error: {payload['error']}", "UNAVAILABLE"
            )
        return payload.get("result")

    def _kodi_pause(self) -> dict[str, Any]:
        try:
            players = self._kodi_rpc("Player.GetActivePlayers") or []
            paused = False
            for player in players[:1]:
                properties = self._kodi_rpc(
                    "Player.GetProperties",
                    {"playerid": player["playerid"], "properties": ["speed"]},
                )
                if properties.get("speed") != 0:
                    self._kodi_rpc(
                        "Player.PlayPause",
                        {"playerid": player["playerid"], "play": False},
                    )
                    paused = True
            return {"paused": paused, "players": len(players)}
        except TransportError as error:
            return {"paused": False, "players": 0, "error": str(error)}

    def _kodi_resume(self) -> dict[str, Any]:
        try:
            players = self._kodi_rpc("Player.GetActivePlayers") or []
            resumed = False
            for player in players[:1]:
                properties = self._kodi_rpc(
                    "Player.GetProperties",
                    {"playerid": player["playerid"], "properties": ["speed"]},
                )
                if properties.get("speed") == 0:
                    self._kodi_rpc(
                        "Player.PlayPause",
                        {"playerid": player["playerid"], "play": True},
                    )
                    resumed = True
            return {"resumed": resumed, "players": len(players)}
        except TransportError as error:
            return {"resumed": False, "players": 0, "error": str(error)}

    def _kodi_windows(self) -> list[int]:
        binary = shutil.which(self.xdotool_bin)
        if not binary:
            return []
        try:
            output = self._xdotool("search", "--onlyvisible", "--class", "kodi")
        except TransportError:
            return []
        return [int(item) for item in output.split() if item.isdigit()]

    def _hide_kodi_windows(self, windows: list[int]) -> None:
        for window in windows:
            try:
                self._xdotool("windowunmap", str(window))
            except TransportError:
                continue

    def _restore_kodi_windows(self, windows: list[int]) -> None:
        for window in windows:
            with suppress(TransportError):
                self._xdotool("windowmap", str(window))

    # ---------- public API ----------

    def status(self) -> dict[str, Any]:
        state = self.runtime_state()
        running = None
        if state:
            running = {
                "pid": state.get("pid"),
                "core": state.get("core"),
                "game": state.get("game"),
                "rom": state.get("rom", ""),
                "started_at": state.get("started_at"),
            }
        return {
            "ok": True,
            "mode": "gaming" if state else "tv",
            "retroarch": {
                "installed": self.installed(),
                "version": self.version(),
                "binary": shutil.which(self.retroarch_bin)
                or (self.retroarch_bin if os.path.sep in self.retroarch_bin else ""),
            },
            "cores": self.cores(),
            "games": self.games(),
            "running": running,
            "config": self.config_summary(),
        }

    def _resolve_launch(
        self, game: Any, core: Any
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        games = self.games()
        if not games:
            raise TransportError(
                "no games installed in the games directory", "UNAVAILABLE"
            )
        if game is None:
            return games[0], {}
        if not isinstance(game, str) or not game.strip():
            raise ValueError("game must be a non-empty string")
        wanted = game.strip().lower()
        for item in games:
            if item["id"].lower() == wanted or item["title"].lower() == wanted:
                return item, {}
        matches = [item for item in games if wanted in item["title"].lower()]
        if len(matches) == 1:
            return matches[0], {}
        raise ValueError(f"game not found: {game}")

    def launch(self, game: Any = None, core: Any = None) -> dict[str, Any]:
        if not self.installed():
            raise TransportError("retroarch is not installed", "UNAVAILABLE")
        if core is not None and (not isinstance(core, str) or not core.strip()):
            raise ValueError("core must be a non-empty string")
        rom, _ = self._resolve_launch(game, core)
        installed = {item["name"]: item["path"] for item in self.cores()}
        core_name = (core or rom.get("core_hint") or "").strip()
        if not core_name:
            raise ValueError(
                f"no libretro core could be inferred for game: {rom['title']}"
            )
        core_path = installed.get(core_name)
        if core_path is None:
            raise ValueError(f"core is not installed: {core_name}")
        if self.is_running():
            self.stop()
        kodi = self._kodi_pause()
        kodi_windows = self._kodi_windows()
        self._hide_kodi_windows(kodi_windows)
        rom_path = Path(rom["path"])
        if not rom_path.is_file():
            raise TransportError(f"rom file is missing: {rom_path}", "UNAVAILABLE")
        argv = [
            self.retroarch_bin,
            "--config",
            str(self.config_path),
            "-L",
            core_path,
            str(rom_path),
        ]
        pid = self._launcher(argv, self._display_env(), self.log_path)
        started_at = time.time()
        window_ready = self._wait_for_window(pid)
        state = {
            "pid": pid,
            "core": core_name,
            "game": rom["id"],
            "rom": str(rom_path),
            "started_at": started_at,
            "kodi_paused": bool(kodi.get("paused")),
            "kodi_windows": kodi_windows,
            "window_ready": window_ready,
            "command": argv,
        }
        if self.runtime_path is not None:
            self.runtime_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.runtime_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state) + "\n", encoding="utf-8")
            os.replace(tmp, self.runtime_path)
        return {
            "ok": True,
            "mode": "gaming",
            "pid": pid,
            "core": core_name,
            "game": rom["id"],
            "window_ready": window_ready,
            "kodi": kodi,
        }

    def input(
        self, action: Any, hold_ms: Any = 120, session_id: Any = "web"
    ) -> dict[str, Any]:
        if isinstance(action, str):
            raw_actions = [action]
        elif isinstance(action, list) and action:
            raw_actions = action
        else:
            raise ValueError(
                "action must be a non-empty string or a non-empty array of strings"
            )
        if len(raw_actions) > MAX_ACTIONS:
            raise ValueError(f"at most {MAX_ACTIONS} actions may be sent per request")
        for item in raw_actions:
            if not isinstance(item, str) or not item.strip() or len(item) > 40:
                raise ValueError(
                    "action must be a non-empty string of at most 40 characters"
                )
        if (
            not isinstance(hold_ms, int)
            or isinstance(hold_ms, bool)
            or not 20 <= hold_ms <= 5000
        ):
            raise ValueError("hold_ms must be an integer between 20 and 5000")
        normalized = [normalize_action(item) for item in raw_actions]
        state = self.runtime_state()
        if state is None:
            raise TransportError("no RetroArch game is running", "UNAVAILABLE")
        results = [self._input_one(name, hold_ms, state) for name in normalized]
        if len(results) == 1:
            return results[0]
        return {
            "ok": True,
            "actions": normalized,
            "results": results,
            "method": "batch",
            "game": state.get("game"),
            "mode": "gaming",
        }

    def _input_one(
        self, normalized: str, hold_ms: int, state: dict[str, Any]
    ) -> dict[str, Any]:
        if normalized in UDP_COMMANDS:
            port = int(
                self.config_summary().get("network_cmd_port", DEFAULT_NETWORK_CMD_PORT)
                or DEFAULT_NETWORK_CMD_PORT
            )
            self._udp_command(UDP_COMMANDS[normalized], port)
            return {
                "ok": True,
                "action": normalized,
                "method": "retroarch-udp",
                "port": port,
                "command": UDP_COMMANDS[normalized],
                "game": state.get("game"),
                "mode": "gaming",
            }
        if normalized == "rewind":
            key = (
                _parse_config(self.config_path).get("input_rewind")
                or DEFAULT_REWIND_KEY
            )
        else:
            key = self.keybindings().get(normalized)
        if key is None:
            raise ValueError(f"unsupported gaming input action: {normalized}")
        window = self.retroarch_window()
        if window is not None:
            with suppress(TransportError):
                self._xdotool("windowfocus", str(window))
        self._xdotool("keydown", key)
        time.sleep(hold_ms / 1000)
        self._xdotool("keyup", key)
        return {
            "ok": True,
            "action": normalized,
            "method": "xdotool",
            "key": key,
            "hold_ms": hold_ms,
            "game": state.get("game"),
            "mode": "gaming",
        }

    def _udp_command(self, command: str, port: int) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(1.0)
                sock.sendto(f"{command}\n".encode(), ("127.0.0.1", port))
        except OSError as error:
            raise TransportError(
                f"retroarch network command failed: {error}", "UNAVAILABLE"
            ) from error

    def stop(self) -> dict[str, Any]:
        state = self.runtime_state()
        stopped = False
        if state:
            pid = int(state["pid"])
            port = int(
                self.config_summary().get("network_cmd_port", DEFAULT_NETWORK_CMD_PORT)
                or DEFAULT_NETWORK_CMD_PORT
            )
            try:
                # QUIT needs the "press again to quit" confirmation: send twice.
                self._udp_command("QUIT", port)
                time.sleep(0.25)
                self._udp_command("QUIT", port)
            except TransportError:
                pass
            deadline = time.monotonic() + 1.5
            while self._pid_alive(pid) and time.monotonic() < deadline:
                time.sleep(0.15)
            if self._pid_alive(pid):
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGTERM)
                deadline = time.monotonic() + 4
                while self._pid_alive(pid) and time.monotonic() < deadline:
                    time.sleep(0.15)
                if self._pid_alive(pid):
                    with suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
                    deadline = time.monotonic() + 2
                    while self._pid_alive(pid) and time.monotonic() < deadline:
                        time.sleep(0.1)
            stopped = True
            self._clear_runtime()
        windows = list((state or {}).get("kodi_windows", []))
        self._restore_kodi_windows(windows)
        kodi = {"resumed": False, "players": 0}
        if state and state.get("kodi_paused"):
            kodi = self._kodi_resume()
        return {"ok": True, "mode": "tv", "stopped": stopped, "kodi": kodi}

    # ---------- config ----------

    def keybindings(self) -> dict[str, str]:
        values = _parse_config(self.config_path)
        bindings = dict(DEFAULT_KEYBINDINGS)
        for action in DEFAULT_KEYBINDINGS:
            stored = values.get(f"input_player1_{action}")
            if stored:
                bindings[action] = stored
        return bindings

    def config_summary(self) -> dict[str, str]:
        values = _parse_config(self.config_path)
        summary = dict(DEFAULT_CONFIG)
        for key in CONFIG_WHITELIST:
            if key in values:
                summary[key] = values[key]
        for action in DEFAULT_KEYBINDINGS:
            key = f"input_player1_{action}"
            if key in values:
                summary[key] = values[key]
        if "input_rewind" in values:
            summary["input_rewind"] = values["input_rewind"]
        return summary

    def get_config(self) -> dict[str, Any]:
        return {
            "ok": True,
            "path": str(self.config_path),
            "config": self.config_summary(),
            "keybindings": self.keybindings(),
        }

    def update_config(self, updates: Any) -> dict[str, Any]:
        if not isinstance(updates, dict) or not updates:
            raise ValueError("updates must be a non-empty JSON object")
        validated: dict[str, str] = {}
        for key, value in sorted(updates.items()):
            if key not in CONFIG_WHITELIST:
                raise ValueError(f"config key is not writable: {key}")
            if isinstance(value, str) and (
                "\n" in value or '"' in value or len(value) > 64
            ):
                raise ValueError(f"invalid value for {key}")
            checked = CONFIG_WHITELIST[key](value)
            if checked is None:
                raise ValueError(f"invalid value for {key}: {value!r}")
            validated[key] = checked
        write_config(self.config_path, validated)
        return {
            "ok": True,
            "path": str(self.config_path),
            "updated": validated,
            "applies_on_next_launch": self.is_running(),
            "config": self.config_summary(),
        }
