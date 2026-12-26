from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from freetv import peripherals
from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def make_device(root: Path, entry: str, name: str, vendor: str, product: str, bus: str = "0003") -> None:
    device = root / "sys" / "class" / "input" / entry
    attrs = device / "device"
    attrs.mkdir(parents=True, exist_ok=True)
    (attrs / "name").write_text(name + "\n", encoding="utf-8")
    (attrs / "id").mkdir(exist_ok=True)
    (attrs / "id" / "vendor").write_text(vendor + "\n", encoding="utf-8")
    (attrs / "id" / "product").write_text(product + "\n", encoding="utf-8")
    (attrs / "id" / "bustype").write_text(bus + "\n", encoding="utf-8")
    input_dir = root / "dev" / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / entry).write_text("", encoding="utf-8")


def make_hardware(root: Path) -> None:
    sysfs = root / "sys"
    dev = root / "dev"
    proc = root / "proc"

    # DRM display connectors
    drm_card = sysfs / "class" / "drm" / "card0-HDMI-A-1"
    drm_card.mkdir(parents=True, exist_ok=True)
    (drm_card / "status").write_text("connected\n", encoding="utf-8")

    # GPU render node
    (dev / "dri").mkdir(parents=True, exist_ok=True)
    (dev / "dri" / "renderD128").write_text("", encoding="utf-8")
    (dev / "dri" / "card0").write_text("", encoding="utf-8")

    # ALSA sound card
    asound = proc / "asound"
    asound.mkdir(parents=True, exist_ok=True)
    (asound / "cards").write_text(" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n", encoding="utf-8")

    # Input nodes
    (dev / "input").mkdir(parents=True, exist_ok=True)
    (dev / "input" / "event0").write_text("", encoding="utf-8")

    # Power supply
    power = sysfs / "class" / "power_supply" / "AC"
    power.mkdir(parents=True, exist_ok=True)
    (power / "online").write_text("1\n", encoding="utf-8")


class GamepadDetectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-peripherals-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_identifies_xbox_switch_playstation_and_generic(self) -> None:
        make_device(self.root, "js0", "Microsoft Xbox Series X Controller", "045e", "0b13")
        make_device(self.root, "js1", "Nintendo Switch Pro Controller", "057e", "2009")
        make_device(self.root, "js2", "Sony Interactive Entertainment DualSense Wireless Controller", "054c", "0ce6")
        make_device(self.root, "js3", "Acme Mystery Stick", "1234", "5678")

        pads = peripherals.detect_gamepads(self.root / "sys", self.root / "dev")
        by_name = {pad["name"]: pad for pad in pads}
        self.assertEqual(len(pads), 4)
        self.assertEqual(by_name["Microsoft Xbox Series X Controller"]["family"], "xbox")
        self.assertEqual(by_name["Microsoft Xbox Series X Controller"]["model"], "xbox")
        self.assertEqual(by_name["Nintendo Switch Pro Controller"]["family"], "switch")
        self.assertEqual(by_name["Nintendo Switch Pro Controller"]["model"], "switch-pro")
        self.assertEqual(by_name["Sony Interactive Entertainment DualSense Wireless Controller"]["family"], "playstation")
        self.assertEqual(by_name["Sony Interactive Entertainment DualSense Wireless Controller"]["model"], "dualsense")
        self.assertEqual(by_name["Acme Mystery Stick"]["family"], "generic")
        self.assertEqual(by_name["Acme Mystery Stick"]["vendor"], "1234")
        self.assertEqual(by_name["Acme Mystery Stick"]["product"], "5678")
        for pad in pads:
            self.assertTrue(pad["device"].startswith(str(self.root / "dev" / "input" / "js")))

    def test_switch_joy_con_and_dualshock4_models(self) -> None:
        make_device(self.root, "js0", "Nintendo Switch Joy-Con (L)", "057e", "2006")
        make_device(self.root, "js1", "Sony Computer Entertainment Wireless Controller", "054c", "09cc")
        pads = {pad["name"]: pad for pad in peripherals.detect_gamepads(self.root / "sys", self.root / "dev")}
        self.assertEqual(pads["Nintendo Switch Joy-Con (L)"]["model"], "switch-joycon")
        self.assertEqual(pads["Sony Computer Entertainment Wireless Controller"]["model"], "dualshock4")

    def test_detects_no_devices_gracefully(self) -> None:
        self.assertEqual(peripherals.detect_gamepads(self.root / "sys", self.root / "dev"), [])
        (self.root / "sys" / "class" / "input").mkdir(parents=True)
        self.assertEqual(peripherals.detect_gamepads(self.root / "sys", self.root / "dev"), [])

    def test_non_gamepad_event_device_is_ignored(self) -> None:
        make_device(self.root, "event0", "Power Button", "0000", "0000")
        self.assertEqual(peripherals.detect_gamepads(self.root / "sys", self.root / "dev"), [])

    def test_j_event_node_symlink_or_duplicate_is_deduplicated(self) -> None:
        make_device(self.root, "js0", "Microsoft Xbox Wireless Controller", "045e", "0b12")
        make_device(self.root, "event5", "Microsoft Xbox Wireless Controller", "045e", "0b12")
        pads = peripherals.detect_gamepads(self.root / "sys", self.root / "dev")
        self.assertEqual(len(pads), 1)
        self.assertEqual(pads[0]["family"], "xbox")


class AutoconfigAndUdevTests(unittest.TestCase):
    def test_autoconfig_contains_expected_layouts_and_face_swaps(self) -> None:
        configs = peripherals.standard_autoconfigs()
        self.assertEqual(len(configs), 5)
        joined = "\n".join(configs.values())
        for marker in (
            'input_driver = "udev"',
            'input_a_btn = "0"',
            'input_a_btn_label = "A"',
            'input_b_btn = "1"',
            'input_l_btn = "4"',
            'input_select_btn = "8"',
            'input_start_btn = "9"',
            'input_l_x_plus_axis = "+0"',
        ):
            self.assertIn(marker, joined)

        by_name = dict(configs)
        xbox = by_name["Xbox_Series_Controller.cfg"]
        switch = by_name["Nintendo_Switch_Pro_Controller.cfg"]
        dualsense = by_name["Sony_DualSense.cfg"]
        self.assertIn('input_a_btn = "0"', xbox)
        self.assertIn('input_b_btn = "1"', xbox)
        # Switch A/B and X/Y physical positions are swapped relative to Xbox.
        self.assertIn('input_a_btn = "1"', switch)
        self.assertIn('input_b_btn = "0"', switch)
        self.assertIn('input_a_btn_label = "A"', switch)
        self.assertIn('input_b_btn = "1"', dualsense)
        self.assertIn('input_a_btn_label = "Cross"', dualsense)

    def test_udev_rules_cover_input_js_event_and_hidraw(self) -> None:
        rules = peripherals.generate_udev_rules()
        self.assertIn('KERNEL=="js*"', rules)
        self.assertIn('KERNEL=="event*"', rules)
        self.assertIn('SUBSYSTEM=="hidraw"', rules)
        self.assertIn('GROUP="input"', rules)
        self.assertIn('TAG+="uaccess"', rules)
        self.assertIn("Xbox", rules)
        self.assertIn("Nintendo", rules)
        self.assertIn("DualSense", rules)

    def test_generate_autoconfig_files_dry_run_and_write(self) -> None:
        tempdir = tempfile.TemporaryDirectory(prefix="freetv-autoconfig-")
        self.addCleanup(tempdir.cleanup)
        target = Path(tempdir.name) / "out"
        pad = {
            "name": "Microsoft Xbox Series X Controller",
            "model": "xbox",
            "vendor": "045e",
            "product": "0b13",
        }
        dry = peripherals.generate_autoconfig_files(target, [pad], dry_run=True)
        self.assertFalse(target.exists())
        self.assertEqual(len(dry), 6)
        self.assertTrue(any(Path(path).name.startswith("Microsoft_Xbox_Series_X_Controller") for path in dry))

        written = peripherals.generate_autoconfig_files(target, [pad], dry_run=False)
        self.assertEqual(len(written), 6)
        for path_str, content in written.items():
            path = Path(path_str)
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_text(encoding="utf-8"), content)


class ReadinessProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-probe-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def probe(self) -> dict:
        return peripherals.hardware_readiness_probe(
            sysfs_root=self.root / "sys",
            dev_root=self.root / "dev",
            proc_root=self.root / "proc",
        )

    def test_ready_when_all_hardware_present(self) -> None:
        make_hardware(self.root)
        report = self.probe()
        self.assertEqual(report["status"], "ready")
        self.assertTrue(report["ready"])
        self.assertEqual(report["counts"], {"ready": 5, "warn": 0, "missing": 0})
        self.assertEqual(report["checks"]["display"]["evidence"], ["card0-HDMI-A-1"])
        self.assertIn("renderD128", report["checks"]["gpu"]["evidence"])

    def test_warn_when_outputs_disconnected_and_power_empty(self) -> None:
        make_hardware(self.root)
        drm = self.root / "sys" / "class" / "drm" / "card0-HDMI-A-1"
        (drm / "status").write_text("disconnected\n", encoding="utf-8")
        shutil.rmtree(self.root / "sys" / "class" / "power_supply" / "AC")
        report = self.probe()
        self.assertEqual(report["status"], "warn")
        self.assertFalse(report["ready"])
        self.assertEqual(report["checks"]["display"]["status"], "warn")
        self.assertEqual(report["checks"]["power"]["status"], "warn")
        self.assertEqual(report["checks"]["gpu"]["status"], "ready")

    def test_missing_when_subsystems_absent(self) -> None:
        report = self.probe()
        self.assertEqual(report["status"], "missing")
        self.assertFalse(report["ready"])
        for name in ("display", "gpu", "audio", "input", "power"):
            self.assertEqual(report["checks"][name]["status"], "missing")
        self.assertEqual(report["counts"]["missing"], 5)
        self.assertEqual(report["gamepads"], [])

    def test_missing_one_subsystem_dominates_overall_status(self) -> None:
        make_hardware(self.root)
        shutil.rmtree(self.root / "proc" / "asound")
        report = self.probe()
        self.assertEqual(report["status"], "missing")
        self.assertEqual(report["counts"], {"ready": 4, "warn": 0, "missing": 1})


class PeripheralCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-cli-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        make_hardware(self.root)
        make_device(self.root, "js0", "Nintendo Switch Pro Controller", "057e", "2009")

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "freetv.peripherals", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_json_output(self) -> None:
        result = self.run_cli(
            "--json",
            "--sysfs-root", str(self.root / "sys"),
            "--dev-root", str(self.root / "dev"),
            "--proc-root", str(self.root / "proc"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "ready")
        self.assertEqual(len(data["gamepads"]), 1)
        self.assertEqual(data["gamepads"][0]["family"], "switch")

    def test_dry_run_reports_without_writing(self) -> None:
        target_dir = self.root / "autoconfig"
        target_rules = self.root / "rules" / "99-freetv.rules"
        result = self.run_cli(
            "--json",
            "--dry-run",
            "--generate-autoconfig", str(target_dir),
            "--generate-udev", str(target_rules),
            "--sysfs-root", str(self.root / "sys"),
            "--dev-root", str(self.root / "dev"),
            "--proc-root", str(self.root / "proc"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["dry_run"])
        self.assertFalse(target_dir.exists())
        self.assertFalse(target_rules.exists())
        self.assertIn(str(target_rules), data["files"])
        self.assertEqual(len(data["files"]), 6)

    def test_writes_autoconfig_and_udev(self) -> None:
        target_dir = self.root / "autoconfig"
        target_rules = self.root / "rules" / "99-freetv.rules"
        result = self.run_cli(
            "--json",
            "--generate-autoconfig", str(target_dir),
            "--generate-udev", str(target_rules),
            "--sysfs-root", str(self.root / "sys"),
            "--dev-root", str(self.root / "dev"),
            "--proc-root", str(self.root / "proc"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(target_rules.is_file())
        self.assertIn('GROUP="input"', target_rules.read_text(encoding="utf-8"))
        cfg_files = list(target_dir.glob("*.cfg"))
        self.assertEqual(len(cfg_files), 5)
        self.assertTrue(any("Nintendo_Switch_Pro_Controller" in path.name for path in cfg_files))

    def test_human_readable_output(self) -> None:
        result = self.run_cli(
            "--sysfs-root", str(self.root / "sys"),
            "--dev-root", str(self.root / "dev"),
            "--proc-root", str(self.root / "proc"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FreeTV hardware preflight", result.stdout)
        self.assertIn("Nintendo Switch Pro Controller", result.stdout)


class HardwarePreflightScriptTests(unittest.TestCase):
    def test_script_passes_bash_syntax_and_forwards_args(self) -> None:
        script = ROOT / "scripts" / "hardware-preflight.sh"
        self.assertTrue(script.is_file())
        syntax = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        temp = tempfile.TemporaryDirectory(prefix="freetv-script-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        make_hardware(root)
        result = subprocess.run(
            ["bash", str(script), "--json", "--sysfs-root", str(root / "sys"),
             "--dev-root", str(root / "dev"), "--proc-root", str(root / "proc")],
            cwd=ROOT, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "ready")


class WebPeripheralStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-web-peripherals-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.kodi = FakeKodiServer()
        self.addCleanup(self.kodi.close)
        media = root / "media"
        media.mkdir()
        state = root / "state"
        transport = LinuxDeviceTransport(self.kodi.url, media_dirs=[media])
        gateway = ToolGateway(
            transport, state,
            audit=AuditLog(state / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv/manifest.linux.json"),
        )
        self.remote = WebRemote(gateway, state / "audit.jsonl")
        self.server = make_server(self.remote, "127.0.0.1", 0)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def request(self, path: str) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            body = response.read().decode()
            content_type = response.getheader("Content-Type", "")
            return response.status, json.loads(body) if "json" in content_type else body
        finally:
            connection.close()

    def test_status_returns_kodi_volume_and_muted(self) -> None:
        self.kodi.kodi.volume = 72
        self.kodi.kodi.muted = True
        status, payload = self.request("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(payload["volume"], 72)
        self.assertTrue(payload["muted"])
        self.assertIn("observation", payload)
        self.assertNotIn("volume", payload["observation"])

    def test_status_reflects_volume_changes(self) -> None:
        status, payload = self.request("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(payload["volume"], 30)
        self.assertFalse(payload["muted"])

    def test_status_degrades_when_transport_has_no_volume_state(self) -> None:
        with mock.patch.object(
            self.remote.session.gateway.transport, "volume_state",
            return_value={},
        ):
            payload = self.remote.status()
        self.assertNotIn("volume", payload)
        self.assertNotIn("muted", payload)

    def test_peripherals_endpoint_returns_probe(self) -> None:
        fake_report = {
            "ok": True,
            "status": "warn",
            "ready": False,
            "counts": {"ready": 4, "warn": 1, "missing": 0},
            "checks": {},
            "gamepads": [{"name": "Microsoft Xbox Series X Controller", "family": "xbox"}],
        }
        with mock.patch.object(peripherals, "hardware_readiness_probe", return_value=fake_report):
            status, payload = self.request("/api/peripherals")
        self.assertEqual(status, 200)
        self.assertEqual(payload, fake_report)

    def test_peripherals_endpoint_uses_real_probe_signature(self) -> None:
        status, payload = self.request("/api/peripherals")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIn(payload["status"], {"ready", "warn", "missing"})
        self.assertIn("checks", payload)
        self.assertIn("gamepads", payload)


class FrontendNodeTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is required for frontend behavior tests")
    def test_gamepad_ux_exports_and_maps_three_layouts(self) -> None:
        assert NODE is not None
        script = r"""
const assert = require('assert');
const core = require('./freetv/static/gamepad-ux.js');
assert.strictEqual(core.DEADZONE, 0.35);
assert.deepStrictEqual(core.PHYSICAL_FACE_MAP.xbox, ['a', 'b', 'x', 'y']);
assert.deepStrictEqual(core.PHYSICAL_FACE_MAP.switch, ['b', 'a', 'y', 'x']);
assert.deepStrictEqual(core.PHYSICAL_FACE_MAP.playstation, ['a', 'b', 'x', 'y']);
assert.strictEqual(core.detectLayoutFromId('Microsoft Xbox Series X Controller'), 'xbox');
assert.strictEqual(core.detectLayoutFromId('Nintendo Switch Pro Controller'), 'switch');
assert.strictEqual(core.detectLayoutFromId('Sony DualSense Wireless Controller'), 'playstation');
assert.strictEqual(core.detectLayoutFromId('Generic USB Pad'), null);
const pressed = idx => ({ pressed: idx === 0 });
const pad = { buttons: [{pressed:true},{pressed:false},{pressed:false},{pressed:false}], axes: [0, 0] };
assert.ok(core.mapStandardGamepad(pad, 'xbox').a);
assert.ok(core.mapStandardGamepad(pad, 'switch').b);
assert.ok(core.mapStandardGamepad(pad, 'switch').b);
assert.ok(core.mapStandardGamepad(pad, 'playstation').a);
// W3C standard: button 1 = east; on Switch physical east is A, mapped to logical 'a'.
const east = { buttons: [{pressed:false},{pressed:true},{pressed:false},{pressed:false}], axes: [0,0] };
assert.ok(core.mapStandardGamepad(east, 'xbox').b);
assert.ok(core.mapStandardGamepad(east, 'switch').a);
assert.ok(core.mapStandardGamepad(east, 'playstation').b);
// Shoulder/dpad/start mapping
const shoulder = { buttons: Array.from({length:17}, (_, i) => ({pressed: i === 4 || i === 6 || i === 9 || i === 12 || i === 16})), axes: [0,0] };
const mapped = core.mapStandardGamepad(shoulder, 'xbox');
assert.ok(mapped.l && mapped.l2 && mapped.start && mapped.up && mapped.home);
// Deadzone: inside threshold ignored, outside mapped to dominant axis.
assert.strictEqual(core.applyDeadzone(0.1, 0.1).direction, '');
assert.strictEqual(core.applyDeadzone(0.36, 0).direction, 'right');
assert.strictEqual(core.applyDeadzone(-0.5, 0.1).direction, 'left');
assert.strictEqual(core.applyDeadzone(0.1, 0.6).direction, 'down');
assert.strictEqual(core.applyDeadzone(0.1, -0.6).direction, 'up');
// axis directional mapping through mapStandardGamepad
assert.ok(core.mapStandardGamepad({ buttons: [], axes: [0, 0.9] }, 'xbox').down);
console.log('gamepad-ux ok');
"""
        result = subprocess.run(
            [NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("gamepad-ux ok", result.stdout)

    @unittest.skipUnless(NODE, "node is required for frontend behavior tests")
    def test_remote_g9n9n_syncs_initial_volume_and_mute_state(self) -> None:
        assert NODE is not None
        script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('freetv/static/remote-g9n9n.js', 'utf8');

function makeClassList(initial) {
  const set = new Set(initial || []);
  return {
    add: c => set.add(c),
    remove: c => set.delete(c),
    toggle: (c, force) => { const on = force === undefined ? !set.has(c) : !!force; if (on) set.add(c); else set.delete(c); return on; },
    contains: c => set.has(c),
    values: () => Array.from(set)
  };
}
function makeEl(id) {
  return {
    id, textContent: '', title: '', attrs: {}, classList: makeClassList(),
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }
  };
}
function run(state) {
  const elements = { volumeLevel: makeEl('volumeLevel'), muteKey: makeEl('muteKey') };
  const intervals = [];
  const root = { FreeTV: { state, api: async () => ({}), sendRemote: async () => ({}) } };
  const document = {
    getElementById: id => elements[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {}
  };
  const sandbox = {
    window: root, document,
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; },
    console, Math, Number, Boolean
  };
  vm.runInNewContext(code, sandbox);
  root.__elements = elements;
  root.__intervals = intervals;
  return root;
}

// Initial refresh state: real volume 72 + muted true reflected immediately.
let root = run({ volume: 72, muted: true });
assert.strictEqual(root.__elements.volumeLevel.textContent, '72%');
assert.ok(root.__elements.muteKey.classList.contains('muted'));
assert.strictEqual(root.__elements.muteKey.attrs['aria-pressed'], 'true');
assert.strictEqual(typeof root.FreeTV.syncRemoteIndicators, 'function');
assert.ok(root.__intervals.some(i => i.ms === 400));

// Mute toggled off updates highlight.
root.FreeTV.state.muted = false;
root.FreeTV.syncRemoteIndicators();
assert.ok(!root.__elements.muteKey.classList.contains('muted'));
assert.strictEqual(root.__elements.muteKey.attrs['aria-pressed'], 'false');

// Legacy responses without volume/muted fall back to 30% and unmuted.
root = run({});
assert.strictEqual(root.__elements.volumeLevel.textContent, '30%');
assert.ok(!root.__elements.muteKey.classList.contains('muted'));
assert.strictEqual(root.__elements.muteKey.attrs['aria-pressed'], 'false');

// Volume clamping is applied.
root = run({ volume: 140, muted: false });
assert.strictEqual(root.__elements.volumeLevel.textContent, '100%');
console.log('remote-g9n9n ok');
"""
        result = subprocess.run(
            [NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("remote-g9n9n ok", result.stdout)

    @unittest.skipUnless(NODE, "node is required for frontend behavior tests")
    def test_console_js_syncs_status_volume_mute_with_legacy_fallback(self) -> None:
        assert NODE is not None
        script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('freetv/static/console.js', 'utf8');
assert.ok(code.includes('if (typeof status.volume === "number") updateVolumeUI(status.volume)'));
assert.ok(code.includes('if (typeof status.muted === "boolean") updateMuteUI(status.muted)'));
assert.ok(code.includes('button.classList.toggle("muted", muted)'));

function makeEl(id) {
  const set = new Set();
  return {
    id, textContent: '', value: '', title: '', checked: false, hidden: false,
    attrs: {}, dataset: {}, style: {},
    classList: {
      add: c => set.add(c), remove: c => set.delete(c),
      toggle: (c, f) => { const on = f === undefined ? !set.has(c) : !!f; if (on) set.add(c); else set.delete(c); return on; },
      contains: c => set.has(c)
    },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener() {}, querySelector: () => null, querySelectorAll: () => [],
    children: [], firstChild: null,
    appendChild(child) { this.children.push(child); this.firstChild = this.children[0] || null; },
    removeChild(child) { this.children = this.children.filter(item => item !== child); this.firstChild = this.children[0] || null; },
    focus() {}, blur() {}
  };
}
const elements = {};
const ids = ['volumeLevel','muteKey','volumeDown','volumeUp','playingState','nowPlayingTitle','mediaMeta',
  'statusDot','statusText','responseView','backendLabel','sessionInput','gamepadDetected'];
for (const id of ids) elements[id] = makeEl(id);
let currentPayload = { ok: true, observation: { state: 'playing' }, volume: 66, muted: true, backend: 'linux' };
const body = makeEl('body');
const document = {
  readyState: 'complete',
  getElementById: id => elements[id] || (elements[id] = makeEl(id)),
  querySelector: () => null, querySelectorAll: () => [], addEventListener() {},
  createElement: tag => makeEl(tag), createTextNode: text => ({ textContent: text }),
  body
};
const root = { document, navigator: { userAgent: 'node' }, console, Math, Number, Boolean, JSON, Date,
  URLSearchParams, URL, encodeURIComponent, decodeURIComponent,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  setInterval: () => 1, setTimeout: () => 1, clearTimeout: () => {},
  fetch: async () => ({ ok: true, status: 200, json: async () => currentPayload }),
  __setPayload: payload => { currentPayload = payload; },
  location: { href: 'http://localhost/', search: '' }, history: { replaceState() {} },
  confirm: () => true, alert: () => {}
};
root.window = root;
const sandbox = { ...root, window: root };
vm.runInNewContext(code, sandbox);
(async () => {
  await root.FreeTV.refresh(false);
  assert.strictEqual(elements.volumeLevel.textContent, '66%');
  assert.strictEqual(root.FreeTV.state.volume, 66);
  assert.strictEqual(root.FreeTV.state.muted, true);
  assert.ok(elements.muteKey.classList.contains('muted'));
  assert.strictEqual(elements.muteKey.attrs['aria-pressed'], 'true');
  // Legacy response without volume/muted keeps prior state and does not throw.
  root.__setPayload({ ok: true, observation: { state: 'playing' }, backend: 'linux' });
  await root.FreeTV.refresh(false);
  assert.strictEqual(elements.volumeLevel.textContent, '66%');
  assert.strictEqual(root.FreeTV.state.volume, 66);
  assert.strictEqual(root.FreeTV.state.muted, true);
  // Fresh unmuted legacy state defaults remain 30% / unmuted.
  root.FreeTV.state.volume = 30;
  root.FreeTV.state.muted = false;
  await root.FreeTV.refresh(false);
  assert.strictEqual(root.FreeTV.state.volume, 30);
  assert.strictEqual(root.FreeTV.state.muted, false);
  console.log('console refresh ok');
})().catch(err => { console.error(err); process.exit(1); });
"""
        result = subprocess.run(
            [NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("console refresh ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
