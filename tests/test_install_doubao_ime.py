from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install-doubao-ime.sh"
PACKAGE = "com.bytedance.android.doubaoime"
COMPONENT = PACKAGE + "/.DoubaoInputMethodService"
PREVIOUS = "com.synthetic.ime/.PreviousService"
APK_URL = "https://lf-wave.doubaocdn.com/obj/doubao-ime/app/android/synthetic.apk"

FAKE_ADB = r'''
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_ADB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
if args[:1] == ["-s"]:
    args = args[2:]
scenario = os.environ.get("FAKE_ADB_SCENARIO", "success")
state = Path(os.environ["FAKE_ADB_STATE"])

def current_ime():
    return state.read_text(encoding="utf-8") if state.exists() else os.environ["FAKE_PREVIOUS_IME"]

if args == ["get-state"]:
    if scenario == "no_device":
        print("error: no devices/emulators found", file=sys.stderr)
        raise SystemExit(1)
    print("device")
elif args[:1] == ["devices"]:
    print("List of devices attached")
elif args[:1] == ["install"]:
    if scenario == "install_failure":
        print("Failure [INSTALL_FAILED_SYNTHETIC]", file=sys.stderr)
        raise SystemExit(1)
    print("Success")
elif args[:4] == ["shell", "settings", "get", "secure"]:
    print(current_ime())
elif args[:4] == ["shell", "ime", "list", "-a"]:
    sys.stdout.write(os.environ["FAKE_PREVIOUS_IME"] + "\r\n")
    if scenario != "no_ime":
        sys.stdout.write(os.environ["FAKE_COMPONENT"] + "\r\n")
elif args[:3] == ["shell", "ime", "enable"]:
    if scenario == "enable_failure":
        print("Error: synthetic enable failure", file=sys.stderr)
        raise SystemExit(1)
    print("Input method " + args[3] + ": now enabled")
elif args[:3] == ["shell", "ime", "set"]:
    if scenario == "set_failure" and args[3] == os.environ["FAKE_COMPONENT"]:
        print("Error: synthetic set failure", file=sys.stderr)
        raise SystemExit(1)
    state.write_text(args[3], encoding="utf-8")
    print("Input method " + args[3] + " selected")
elif args[:3] == ["shell", "pm", "grant"]:
    print("Granted synthetic microphone permission")
else:
    print("unexpected fake adb call: " + repr(args), file=sys.stderr)
    raise SystemExit(90)
'''

FAKE_CURL = r'''
import json
import os
import sys

args = sys.argv[1:]
url = args[-1]
with open(os.environ["FAKE_CURL_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
output = args[args.index("--output") + 1]
scenario = os.environ.get("FAKE_CURL_SCENARIO", "success")
if scenario == "metadata_failure" and "/api/v1/" in url:
    print("curl: (22) synthetic metadata failure", file=sys.stderr)
    raise SystemExit(22)
if "/api/v1/" in url:
    with open(output, "w", encoding="utf-8") as target:
        json.dump({"code": 0, "data": {
            "release_date": "2026.12.21", "url": os.environ["FAKE_APK_URL"],
            "version_code": 100511012, "version_name": "V1.5.11",
        }, "msg": "success"}, target)
elif url.endswith(".apk"):
    with open(output, "wb") as target:
        target.write(b"PK\x03\x04synthetic-apk")
else:
    print("unexpected fake curl URL: " + url, file=sys.stderr)
    raise SystemExit(90)
'''


class InstallDoubaoImeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-doubao-test-")
        self.addCleanup(self.temporary.cleanup)
        self.temp = Path(self.temporary.name)
        self.bin = self.temp / "bin"
        self.bin.mkdir()
        self.adb_log = self.temp / "adb.jsonl"
        self.curl_log = self.temp / "curl.jsonl"
        self.state = self.temp / "current-ime.txt"
        self.cache = self.temp / "cache"
        self._executable("adb", FAKE_ADB)
        self._executable("curl", FAKE_CURL)
        self.env = {
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.temp / "home"),
            "ADB": str(self.bin / "adb"),
            "CURL": str(self.bin / "curl"),
            "PYTHON": sys.executable,
            "DOUBAO_IME_CACHE_DIR": str(self.cache),
            "FAKE_ADB_LOG": str(self.adb_log),
            "FAKE_CURL_LOG": str(self.curl_log),
            "FAKE_ADB_STATE": str(self.state),
            "FAKE_PREVIOUS_IME": PREVIOUS,
            "FAKE_COMPONENT": COMPONENT,
            "FAKE_APK_URL": APK_URL,
        }

    def _executable(self, name: str, content: str) -> None:
        path = self.bin / name
        path.write_text("#!" + sys.executable + "\n" + textwrap.dedent(content), encoding="utf-8")
        path.chmod(0o755)

    def run_installer(self, *args: str, env: dict[str, str] | None = None,
                      scenario: str = "success") -> subprocess.CompletedProcess[str]:
        environment = self.env.copy()
        environment["FAKE_ADB_SCENARIO"] = scenario
        if env:
            environment.update(env)
        return subprocess.run(
            ["bash", str(SCRIPT), *args], cwd=ROOT, env=environment,
            text=True, capture_output=True, timeout=20, check=False,
        )

    def calls(self, path: Path) -> list[list[str]]:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def local_apk(self) -> Path:
        path = self.temp / "synthetic.apk"
        path.write_bytes(b"PK\x03\x04synthetic-local-apk")
        return path

    def test_success_is_idempotent_and_reuses_only_the_apk_download(self) -> None:
        for _ in range(2):
            result = self.run_installer("--serial", "synthetic-serial")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Doubao IME is enabled and selected", result.stdout)
        adb = self.calls(self.adb_log)
        installs = [call for call in adb if "install" in call]
        self.assertEqual(len(installs), 2)
        self.assertTrue(all("-r" in call and "-g" not in call for call in installs))
        self.assertTrue(all(call[:2] == ["-s", "synthetic-serial"] for call in adb))
        flattened = [item for call in adb for item in call]
        self.assertIn("android.permission.RECORD_AUDIO", flattened)
        self.assertNotIn("disable", flattened)
        self.assertNotIn("root", flattened)
        self.assertNotIn("su", flattened)
        self.assertEqual(self.state.read_text(encoding="utf-8"), COMPONENT)
        downloaded = [call for call in self.calls(self.curl_log) if call[-1] == APK_URL]
        self.assertEqual(len(downloaded), 1)

    def test_local_apk_environment_and_android_serial_bypass_network(self) -> None:
        result = self.run_installer(env={
            "DOUBAO_IME_APK": str(self.local_apk()),
            "ANDROID_SERIAL": "environment-serial",
            "CURL": str(self.temp / "must-not-be-used"),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.curl_log.exists())
        self.assertTrue(all(call[:2] == ["-s", "environment-serial"] for call in self.calls(self.adb_log)))

    def test_no_connected_device_fails_before_install(self) -> None:
        result = self.run_installer(scenario="no_device")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("connect and authorize", result.stderr)
        self.assertFalse(any("install" in call for call in self.calls(self.adb_log)))

    def test_missing_ime_service_does_not_change_default(self) -> None:
        result = self.run_installer(scenario="no_ime")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no Doubao IME service", result.stderr)
        calls = self.calls(self.adb_log)
        self.assertTrue(any("install" in call for call in calls))
        self.assertFalse(any("enable" in call or "set" in call for call in calls))
        self.assertFalse(self.state.exists())

    def test_install_failure_does_not_grant_or_switch(self) -> None:
        result = self.run_installer(scenario="install_failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("adb install failed", result.stderr)
        flattened = [item for call in self.calls(self.adb_log) for item in call]
        self.assertNotIn("grant", flattened)
        self.assertNotIn("enable", flattened)
        self.assertNotIn("set", flattened)

    def test_enable_failure_leaves_previous_default_selected(self) -> None:
        result = self.run_installer(scenario="enable_failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("previous default IME is unchanged", result.stderr)
        self.assertFalse(self.state.exists())
        self.assertFalse(any("set" in call for call in self.calls(self.adb_log)))

    def test_set_failure_restores_previous_default(self) -> None:
        result = self.run_installer(scenario="set_failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Restoring previous default IME", result.stderr)
        set_calls = [call for call in self.calls(self.adb_log) if "set" in call]
        self.assertEqual(set_calls[-1][-1], PREVIOUS)
        self.assertEqual(self.state.read_text(encoding="utf-8"), PREVIOUS)

    def test_sha256_mismatch_stops_before_install(self) -> None:
        result = self.run_installer(env={
            "DOUBAO_IME_APK": str(self.local_apk()),
            "DOUBAO_IME_SHA256": "0" * 64,
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertFalse(any("install" in call for call in self.calls(self.adb_log)))

    def test_metadata_failure_has_official_manual_fallback(self) -> None:
        result = self.run_installer(env={"FAKE_CURL_SCENARIO": "metadata_failure"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("https://shurufa.doubao.com/", result.stderr)
        self.assertIn("--apk", result.stderr)
        self.assertFalse(any("install" in call for call in self.calls(self.adb_log)))

    def test_unofficial_download_host_is_rejected(self) -> None:
        result = self.run_installer(env={
            "DOUBAO_IME_APK_URL": "https://downloads.example.invalid/synthetic.apk",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unofficial APK source", result.stderr)
        self.assertFalse(self.curl_log.exists())
        self.assertFalse(any("install" in call for call in self.calls(self.adb_log)))


if __name__ == "__main__":
    unittest.main()
