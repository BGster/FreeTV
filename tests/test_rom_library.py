from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from freetv.gaming import GamingManager
from freetv.rom_library import (
    ROM_CORES,
    ROM_EXTENSIONS,
    RomLibrary,
    RomLibraryError,
    core_for_extension,
    sha256_file,
)


class RomMappingTests(unittest.TestCase):
    def test_whitelisted_extensions_map_to_libretro_cores(self) -> None:
        self.assertEqual(
            ROM_EXTENSIONS,
            (".nes", ".sfc", ".smc", ".gb", ".gbc", ".gba", ".md", ".gen", ".bin"),
        )
        for extension in ROM_EXTENSIONS:
            self.assertIn(extension, ROM_CORES)
            self.assertEqual(core_for_extension(extension), ROM_CORES[extension])
            self.assertEqual(core_for_extension(extension.upper()), ROM_CORES[extension])
            self.assertEqual(core_for_extension(extension.lstrip(".")), ROM_CORES[extension])
        self.assertEqual(core_for_extension(" .NES "), "nestopia")
        self.assertEqual(core_for_extension(".sfc"), "snes9x")
        self.assertEqual(core_for_extension(".smc"), "snes9x")
        self.assertEqual(core_for_extension(".gb"), "gambatte")
        self.assertEqual(core_for_extension(".gbc"), "gambatte")
        self.assertEqual(core_for_extension(".gba"), "mgba")
        for extension in (".md", ".gen", ".bin"):
            self.assertEqual(core_for_extension(extension), "genesisplusgx")
        for bad in (".txt", ".zip", "", ".state"):
            with self.assertRaises(RomLibraryError):
                core_for_extension(bad)


class RomLibraryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-rom-library-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.games_dir = self.root / "games"
        self.games_dir.mkdir()
        self.saves_dir = self.root / "saves"
        self.saves_dir.mkdir()
        self.library = RomLibrary(self.games_dir, save_dirs=[self.saves_dir])

    def write(self, path: Path, payload: bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path


class RomScanningTests(RomLibraryTestCase):
    def test_scan_roms_whitelists_computes_digests_and_sorts(self) -> None:
        nes_bytes = b"synthetic-nes-rom"
        gba_bytes = b"synthetic-gba-rom-payload"
        self.write(self.games_dir / "mario.nes", nes_bytes)
        self.write(self.games_dir / "sub" / "advance.GBA", gba_bytes)
        self.write(self.games_dir / "notes.txt", b"not a rom")
        (self.games_dir / "sub" / "notes.xyz").write_text("markdown", encoding="utf-8")

        roms = self.library.scan_roms()
        self.assertEqual([rom["relative_path"] for rom in roms], ["mario.nes", "sub/advance.GBA"])
        mario, advance = roms
        self.assertEqual(mario["id"], "mario.nes")
        self.assertEqual(mario["name"], "mario.nes")
        self.assertEqual(mario["title"], "mario")
        self.assertEqual(mario["extension"], ".nes")
        self.assertEqual(mario["core"], "nestopia")
        self.assertEqual(mario["size_bytes"], len(nes_bytes))
        self.assertEqual(mario["sha256"], hashlib.sha256(nes_bytes).hexdigest())
        self.assertEqual(Path(mario["path"]), self.games_dir / "mario.nes")
        self.assertEqual(advance["extension"], ".gba")
        self.assertEqual(advance["core"], "mgba")
        self.assertEqual(advance["sha256"], hashlib.sha256(gba_bytes).hexdigest())
        self.assertEqual(advance["size_bytes"], len(gba_bytes))
        self.assertEqual(self.library.list_roms(), roms)

        inspected = self.library.inspect_rom("sub/advance.GBA")
        self.assertEqual(inspected["sha256"], advance["sha256"])
        self.assertEqual(inspected["core"], "mgba")
        self.assertEqual(sha256_file(self.games_dir / "mario.nes"), mario["sha256"])

    def test_scan_skips_symlinks_and_outside_targets(self) -> None:
        outside = self.root / "outside.nes"
        outside.write_bytes(b"outside-rom")
        os.symlink(outside, self.games_dir / "linked.nes")
        outside_dir = self.root / "outside-dir"
        outside_dir.mkdir()
        (outside_dir / "hidden.gb").write_bytes(b"hidden")
        os.symlink(outside_dir, self.games_dir / "linked-dir")
        self.write(self.games_dir / "real.gb", b"real")

        roms = self.library.scan_roms()
        self.assertEqual([rom["relative_path"] for rom in roms], ["real.gb"])
        with self.assertRaises(RomLibraryError):
            self.library.inspect_rom("linked.nes")
        with self.assertRaises(RomLibraryError):
            self.library.inspect_rom("linked-dir/hidden.gb")

    def test_inspect_rom_rejects_unsafe_and_unsupported_paths(self) -> None:
        self.write(self.games_dir / "ok.sfc", b"sfc")
        self.write(self.root / "outside.nes", b"outside")
        self.write(self.games_dir / "readme.txt", b"text")

        for unsafe in (
            "../outside.nes",
            "sub/../../outside.nes",
            str(self.root / "outside.nes"),
            "/etc/passwd",
            "",
            "   ",
            "nul.nes\x00",
        ):
            with self.assertRaises(RomLibraryError):
                self.library.inspect_rom(unsafe)
        with self.assertRaises(RomLibraryError):
            self.library.inspect_rom("readme.txt")
        with self.assertRaises(FileNotFoundError):
            self.library.inspect_rom("missing.nes")
        with self.assertRaises(FileNotFoundError):
            RomLibrary(self.root / "no-games").inspect_rom("x.nes")
        self.assertEqual(RomLibrary(self.root / "no-games").scan_roms(), [])


class RomSaveTests(RomLibraryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write(self.saves_dir / "mario.state", b"state-auto")
        self.write(self.saves_dir / "mario.state1", b"state-1")
        self.write(self.saves_dir / "mario.state9", b"state-9")
        self.write(self.saves_dir / "mario.srm", b"sram")
        self.write(self.saves_dir / "zelda" / "link.state2", b"nested-state")
        self.write(self.saves_dir / "zelda" / "notes.txt", b"ignore")
        self.write(self.saves_dir / "mario.state0", b"invalid-slot")
        self.write(self.saves_dir / "mario.bak", b"ignore")

    def test_scan_and_group_saves_with_metadata(self) -> None:
        entries = self.library.scan_save_entries()
        names = [entry["name"] for entry in entries]
        self.assertEqual(
            names,
            ["mario.srm", "mario.state", "mario.state1", "mario.state9", "link.state2"],
        )
        by_name = {entry["name"]: entry for entry in entries}
        auto = by_name["mario.state"]
        self.assertEqual(auto["game"], "mario")
        self.assertEqual(auto["kind"], "state")
        self.assertIsNone(auto["slot"])
        self.assertEqual(auto["relative_path"], "mario.state")
        self.assertEqual(auto["size_bytes"], len(b"state-auto"))
        self.assertEqual(by_name["mario.state1"]["slot"], 1)
        self.assertEqual(by_name["mario.state9"]["slot"], 9)
        self.assertEqual(by_name["mario.srm"]["kind"], "sram")
        self.assertEqual(by_name["link.state2"]["game"], "zelda/link")
        self.assertEqual(by_name["link.state2"]["slot"], 2)

        groups = self.library.list_saves()
        self.assertEqual([group["game"] for group in groups], ["mario", "zelda/link"])
        self.assertEqual(
            [save["name"] for save in groups[0]["saves"]],
            ["mario.srm", "mario.state", "mario.state1", "mario.state9"],
        )
        self.assertEqual([save["name"] for save in groups[1]["saves"]], ["link.state2"])
        self.assertEqual(
            [entry["name"] for entry in self.library.saves_for_game("MARIO")],
            ["mario.srm", "mario.state", "mario.state1", "mario.state9"],
        )
        self.assertEqual(self.library.saves_for_game("unknown"), [])
        self.assertEqual(self.library.saves_for_game(""), [])

        metadata = self.library.save_metadata("mario.state1")
        self.assertEqual(metadata["slot"], 1)
        self.assertEqual(metadata["kind"], "state")
        self.assertEqual(self.library.get_save_metadata("zelda/link.state2")["game"], "zelda/link")
        with self.assertRaises(RomLibraryError):
            self.library.save_metadata("mario.bak")
        with self.assertRaises(FileNotFoundError):
            self.library.save_metadata("missing.state")

    def test_delete_save_is_safe_and_never_follows_symlinks(self) -> None:
        deleted = self.library.delete_save("mario.state1")
        self.assertTrue(deleted["ok"])
        self.assertEqual(deleted["deleted"], "mario.state1")
        self.assertEqual(deleted["relative_path"], "mario.state1")
        self.assertFalse((self.saves_dir / "mario.state1").exists())
        self.assertTrue((self.saves_dir / "mario.state").exists())
        self.assertEqual(
            [entry["name"] for entry in self.library.saves_for_game("mario")],
            ["mario.srm", "mario.state", "mario.state9"],
        )

        outside = self.root / "outside.state"
        outside.write_bytes(b"keep-me")
        os.symlink(outside, self.saves_dir / "evil.state")
        for unsafe in (
            "../outside.state",
            str(self.saves_dir / "mario.state"),
            "mario.nes",
            "mario.bak",
            "",
            ".\x00/state",
        ):
            with self.assertRaises(RomLibraryError):
                self.library.delete_save(unsafe)
        with self.assertRaises(RomLibraryError):
            self.library.delete_save("evil.state")
        self.assertTrue(outside.exists())
        self.assertTrue((self.saves_dir / "mario.state").exists())
        with self.assertRaises(FileNotFoundError):
            self.library.delete_save("mario.state2")

        removed = self.library.remove_save("zelda/link.state2")
        self.assertEqual(removed["relative_path"], "zelda/link.state2")
        self.assertFalse((self.saves_dir / "zelda" / "link.state2").exists())

    def test_ambiguous_save_across_save_dirs_is_rejected_but_listing_merges(self) -> None:
        second = self.root / "saves2"
        second.mkdir()
        self.write(second / "mario.state", b"other-state")
        self.write(second / "metroid.state", b"metroid")
        library = RomLibrary(self.games_dir, save_dirs=[self.saves_dir, second])

        names = [entry["name"] for entry in library.scan_save_entries()]
        self.assertIn("mario.state", names)
        self.assertIn("metroid.state", names)
        with self.assertRaises(RomLibraryError) as context:
            library.delete_save("mario.state")
        self.assertIn("ambiguous", str(context.exception))
        self.assertTrue((self.saves_dir / "mario.state").exists())
        self.assertTrue((second / "mario.state").exists())
        removed = library.delete_save("metroid.state")
        self.assertEqual(removed["deleted"], "metroid.state")
        self.assertFalse((second / "metroid.state").exists())

    def test_gaming_manager_links_rom_library_and_save_groups(self) -> None:
        self.write(self.games_dir / "contra.nes", b"contra")
        self.write(self.games_dir / "contra.state", b"contra-state")
        manager = GamingManager(state_dir=self.root / "state", games_dir=self.games_dir)
        self.assertEqual(manager.rom_library().games_dir, self.games_dir)
        self.assertEqual([rom["core"] for rom in manager.roms()], ["nestopia"])
        groups = manager.save_groups()
        self.assertEqual([group["game"] for group in groups], ["contra"])
        self.assertEqual([save["name"] for save in groups[0]["saves"]], ["contra.state"])


if __name__ == "__main__":
    unittest.main()
