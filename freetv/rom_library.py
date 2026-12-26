"""Safe RetroArch ROM scanning, libretro core mapping and save-state management.

Every path that names a ROM or save is validated before use: absolute paths,
``..`` traversal, symlinks and unknown extensions are rejected.  This module
never launches RetroArch; :class:`freetv.gaming.GamingManager` layers launch and
input control on top of the same games directory.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROM_EXTENSIONS = (".nes", ".sfc", ".smc", ".gb", ".gbc", ".gba", ".md", ".gen", ".bin")

ROM_CORES = {
    ".nes": "nestopia",
    ".sfc": "snes9x",
    ".smc": "snes9x",
    ".gb": "gambatte",
    ".gbc": "gambatte",
    ".gba": "mgba",
    ".md": "genesisplusgx",
    ".gen": "genesisplusgx",
    ".bin": "genesisplusgx",
}

_STATE_RE = re.compile(r"^(?P<game>.+)\.state(?P<slot>[1-9])?$", re.IGNORECASE)
_SRAM_RE = re.compile(r"^(?P<game>.+)\.srm$", re.IGNORECASE)
_HASH_CHUNK = 1024 * 1024


class RomLibraryError(ValueError):
    """Raised when a ROM or save path is unsafe or not supported."""


def core_for_extension(extension: str) -> str:
    suffix = extension.strip().lower()
    if suffix and not suffix.startswith("."):
        suffix = f".{suffix}"
    try:
        return ROM_CORES[suffix]
    except KeyError:
        raise RomLibraryError(f"unsupported ROM extension: {extension!r}") from None


def _safe_relative_path(raw: str | os.PathLike[str]) -> Path:
    text = os.fspath(raw)
    if not isinstance(text, str) or not text.strip():
        raise RomLibraryError("path must not be empty")
    if "\x00" in text:
        raise RomLibraryError("path must not contain NUL bytes")
    candidate = Path(text)
    if candidate.is_absolute():
        raise RomLibraryError("absolute paths are not allowed")
    if any(part in {"..", ""} for part in candidate.parts):
        raise RomLibraryError("path traversal is not allowed")
    if any(part == "." for part in candidate.parts):
        candidate = Path(*[part for part in candidate.parts if part != "."])
    if not candidate.parts:
        raise RomLibraryError("path must name a file")
    return candidate


def _within(root: Path, target: Path) -> bool:
    try:
        target.relative_to(root)
        return True
    except ValueError:
        return False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _classify_save(filename: str) -> tuple[str, str, int | None] | None:
    state_match = _STATE_RE.match(filename)
    if state_match:
        slot_raw = state_match.group("slot")
        return state_match.group("game"), "state", int(slot_raw) if slot_raw else None
    sram_match = _SRAM_RE.match(filename)
    if sram_match:
        return sram_match.group("game"), "sram", None
    return None


class RomLibrary:
    """Read-only ROM catalogue plus safe save-state inspection/deletion."""

    def __init__(
        self,
        games_dir: Path | str = "/var/lib/freetv/games",
        *,
        save_dirs: Sequence[Path | str] | None = None,
        state_dirs: Sequence[Path | str] | None = None,
    ) -> None:
        self.games_dir = Path(games_dir)
        dirs: list[Path] = []
        for item in [*(save_dirs or ()), *(state_dirs or ())]:
            candidate = Path(item)
            if candidate not in dirs:
                dirs.append(candidate)
        if not dirs:
            dirs = [self.games_dir]
        self.save_dirs = dirs

    # ---------- ROMs ----------

    def _rom_metadata(self, root: Path, path: Path) -> dict[str, Any]:
        relative = path.relative_to(root)
        suffix = path.suffix.lower()
        return {
            "id": relative.as_posix(),
            "name": path.name,
            "title": path.stem,
            "relative_path": relative.as_posix(),
            "path": str(path),
            "extension": suffix,
            "core": core_for_extension(suffix),
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }

    def scan_roms(self) -> list[dict[str, Any]]:
        """Return whitelisted, non-symlink ROMs with core mapping and SHA256."""
        root = self.games_dir
        if root.is_symlink() or not root.is_dir():
            return []
        resolved_root = root.resolve()
        roms: list[dict[str, Any]] = []
        for current, dirs, files in os.walk(root, followlinks=False):
            current_path = Path(current)
            dirs[:] = sorted(
                name for name in dirs
                if name != ".." and not (current_path / name).is_symlink()
                and _within(resolved_root, (current_path / name).resolve())
            )
            for name in sorted(files):
                path = current_path / name
                if path.is_symlink() or ".." in Path(name).parts:
                    continue
                if path.suffix.lower() not in ROM_EXTENSIONS:
                    continue
                if not _within(resolved_root, path.resolve()):
                    continue
                try:
                    if not path.is_file():
                        continue
                    roms.append(self._rom_metadata(root, path))
                except OSError:
                    continue
        return sorted(roms, key=lambda item: item["relative_path"].casefold())

    list_roms = scan_roms

    def _resolve_rom(self, relative_path: str | os.PathLike[str]) -> tuple[Path, Path]:
        if self.games_dir.is_symlink() or not self.games_dir.is_dir():
            raise FileNotFoundError(f"games directory not found: {self.games_dir}")
        relative = _safe_relative_path(relative_path)
        root = self.games_dir.resolve()
        target = (self.games_dir / relative).resolve()
        if not _within(root, target):
            raise RomLibraryError("path traversal is not allowed")
        # Re-check the lexical path component by component for symlink targets.
        current = self.games_dir
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise RomLibraryError("symlinks are not allowed")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"ROM not found: {relative.as_posix()}")
        if target.suffix.lower() not in ROM_EXTENSIONS:
            raise RomLibraryError(f"unsupported ROM extension: {target.suffix!r}")
        return relative, target

    def inspect_rom(self, relative_path: str | os.PathLike[str]) -> dict[str, Any]:
        relative, target = self._resolve_rom(relative_path)
        metadata = self._rom_metadata(self.games_dir, self.games_dir / relative)
        metadata["path"] = str(target)
        return metadata

    # ---------- saves ----------

    def _save_metadata(self, base: Path, path: Path) -> dict[str, Any] | None:
        classified = _classify_save(path.name)
        if classified is None:
            return None
        game_raw, kind, slot = classified
        relative = path.relative_to(base)
        parent = relative.parent.as_posix()
        game = game_raw if parent == "." else f"{parent}/{game_raw}"
        stat = path.stat()
        return {
            "name": path.name,
            "game": game,
            "kind": kind,
            "slot": slot,
            "relative_path": relative.as_posix(),
            "path": str(path),
            "size_bytes": stat.st_size,
            "modified_at": stat.st_mtime,
        }

    def _save_dirs_existing(self) -> list[tuple[Path, Path]]:
        roots: list[tuple[Path, Path]] = []
        seen: set[str] = set()
        for directory in self.save_dirs:
            if directory.is_symlink() or not directory.is_dir():
                continue
            resolved = directory.resolve()
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            roots.append((directory, resolved))
        return roots

    def scan_save_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for base, resolved_base in self._save_dirs_existing():
            for current, dirs, files in os.walk(base, followlinks=False):
                current_path = Path(current)
                dirs[:] = sorted(
                    name for name in dirs
                    if name != ".." and not (current_path / name).is_symlink()
                    and _within(resolved_base, (current_path / name).resolve())
                )
                for name in sorted(files):
                    path = current_path / name
                    if path.is_symlink() or ".." in Path(name).parts:
                        continue
                    if _classify_save(name) is None:
                        continue
                    if not _within(resolved_base, path.resolve()):
                        continue
                    try:
                        if not path.is_file():
                            continue
                        metadata = self._save_metadata(base, path)
                    except OSError:
                        continue
                    if metadata is not None:
                        entries.append(metadata)
        return sorted(entries, key=lambda item: (item["game"].casefold(), item["name"].casefold()))

    def list_saves(self) -> list[dict[str, Any]]:
        """Group save files by game, sorted deterministically."""
        groups: dict[str, list[dict[str, Any]]] = {}
        for entry in self.scan_save_entries():
            groups.setdefault(entry["game"], []).append(entry)
        return [
            {"game": game, "saves": groups[game]}
            for game in sorted(groups, key=str.casefold)
        ]

    def saves_for_game(self, game: str) -> list[dict[str, Any]]:
        key = (game or "").strip().casefold()
        if not key:
            return []
        return [entry for entry in self.scan_save_entries() if entry["game"].casefold() == key]

    def _resolve_save(self, relative_path: str | os.PathLike[str]) -> tuple[Path, Path]:
        relative = _safe_relative_path(relative_path)
        if _classify_save(relative.name) is None:
            raise RomLibraryError(f"not a RetroArch save file: {relative.name!r}")
        matches: list[tuple[Path, Path]] = []
        for base, resolved_base in self._save_dirs_existing():
            current = base
            unsafe = False
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    unsafe = True
                    break
            if unsafe:
                raise RomLibraryError("symlinks are not allowed")
            target = (base / relative).resolve()
            if not _within(resolved_base, target):
                raise RomLibraryError("path traversal is not allowed")
            if target.exists() and target.is_file():
                matches.append((base, base / relative))
        if not matches:
            raise FileNotFoundError(f"save file not found: {relative.as_posix()}")
        if len(matches) > 1:
            raise RomLibraryError(f"save file name is ambiguous: {relative.as_posix()}")
        return matches[0]

    def save_metadata(self, relative_path: str | os.PathLike[str]) -> dict[str, Any]:
        base, path = self._resolve_save(relative_path)
        metadata = self._save_metadata(base, path)
        if metadata is None:
            raise RomLibraryError(f"not a RetroArch save file: {path.name!r}")
        return metadata

    get_save_metadata = save_metadata

    def delete_save(self, relative_path: str | os.PathLike[str]) -> dict[str, Any]:
        """Delete one validated save file by safe relative name; never follows symlinks."""
        base, path = self._resolve_save(relative_path)
        metadata = self._save_metadata(base, path)
        target = path.resolve()
        target.relative_to(base.resolve())  # defensive: must stay inside the save dir
        target.unlink()
        return {
            "ok": True,
            "deleted": metadata["name"] if metadata else path.name,
            "relative_path": metadata["relative_path"] if metadata else path.name,
            "path": str(path),
        }

    remove_save = delete_save
