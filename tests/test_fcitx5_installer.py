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
SCRIPT = ROOT / "scripts" / "install-fcitx5-voice-input.sh"
SECRET = "-".join(("synthetic", "volc", "installer", "secret"))
FAKE_CURL = """
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_CURL_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
url = args[-1]
if "-o" in args:
    output = args[args.index("-o") + 1]
    Path(output).write_bytes(b"fake-deb-payload")
else:
    print(os.environ.get("FAKE_RELEASE_JSON", '{"assets": []}'))
"""
FAKE_APT = """
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_APT_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
target = os.environ.get("FAKE_PLUGIN_TARGET", "")
if target and args[:1] == ["install"]:
    plugin = Path(target)
    plugin.parent.mkdir(parents=True, exist_ok=True)
    plugin.write_bytes(b"fake plugin")
"""


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-fcitx5-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.home = self.root / "home"
        self.curl_log = self.root / "curl.jsonl"
        self.apt_log = self.root / "apt.jsonl"
        self._executable("uname", '#!/bin/sh\nprintf "%s\\n" "${FAKE_UNAME_M:-x86_64}"\n')
        self._executable("curl", FAKE_CURL)
        self._executable("apt-get", FAKE_APT)
        self._executable("sudo", '#!/bin/sh\nexec "$@"\n')
        self.base_env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("FREETV_")
        }
        self.base_env.update({
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(self.home),
            "FREETV_FCITX5_PLATFORM": "",
            "FAKE_UNAME_M": "x86_64",
            "FAKE_CURL_LOG": str(self.curl_log),
            "FAKE_APT_LOG": str(self.apt_log),
            "FAKE_PLUGIN_TARGET": "",
            "FAKE_RELEASE_JSON": json.dumps({"assets": []}),
        })

    def _executable(self, name: str, content: str) -> Path:
        path = self.bin / name
        body = content if content.startswith("#!") else (
            "#!" + sys.executable + "\n" + textwrap.dedent(content)
        )
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
        return path

    def add_fcitx5(self) -> None:
        self._executable("fcitx5", """
            import sys
            if "--version" in sys.argv:
                print("fcitx5 5.1.7")
            else:
                print("fcitx5")
        """)

    def env(self, **overrides: str) -> dict[str, str]:
        result = self.base_env.copy()
        result.update(overrides)
        return result

    def run_installer(self, *args: str, env: dict[str, str] | None = None,
                      without_fcitx5: bool = False) -> subprocess.CompletedProcess[str]:
        environment = self.env() if env is None else env
        if without_fcitx5:
            parts = []
            for entry in environment["PATH"].split(os.pathsep):
                if entry and not (Path(entry) / "fcitx5").exists():
                    parts.append(entry)
            environment = dict(environment, PATH=os.pathsep.join(parts))
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=ROOT,
            env=environment,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )

    def log_calls(self, path: Path) -> list[list[str]]:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    def assert_no_secret(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertNotIn(SECRET, result.stdout)
        self.assertNotIn(SECRET, result.stderr)

    def assets(self, *names: str) -> list[dict[str, str]]:
        return [
            {
                "name": name,
                "browser_download_url": "https://example.invalid/" + name,
            }
            for name in names
        ]

    def plugin_path(self) -> Path:
        return self.root / "plugins" / "voice-input-addon.so"

    def test_check_reports_progress_and_exit_codes(self) -> None:
        missing = self.run_installer("--check", "--home", str(self.home), without_fcitx5=True)
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertIn("arch=amd64", missing.stdout)
        self.assertIn("plugin=missing", missing.stdout)
        self.assertIn("config_main=missing", missing.stdout)

        self.add_fcitx5()
        no_plugin = self.run_installer("--check", "--home", str(self.home))
        self.assertEqual(no_plugin.returncode, 3, no_plugin.stderr)
        self.assertIn("version=fcitx5 5.1.7", no_plugin.stdout)
        self.assertIn("plugin=missing", no_plugin.stdout)

        configured = self.run_installer(
            "--config-only", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        self.assertEqual(configured.returncode, 0, configured.stderr)
        self.assert_no_secret(configured)
        checked = self.run_installer("--check", "--home", str(self.home))
        self.assertEqual(checked.returncode, 3, checked.stderr)
        self.assertIn("config_main=present", checked.stdout)
        self.assertIn("config_volcengine=present", checked.stdout)

        plugin = self.plugin_path()
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_bytes(b"fake plugin")
        ready = self.run_installer(
            "--check", "--home", str(self.home),
            env=self.env(FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH=str(plugin)),
        )
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertIn(f"plugin={plugin}", ready.stdout)

    def test_config_only_writes_0600_and_never_echoes_secret(self) -> None:
        result = self.run_installer(
            "--config-only", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_no_secret(result)
        conf_dir = self.home / ".config" / "fcitx5" / "conf"
        main_conf = conf_dir / "voiceinput.conf"
        volc_conf = conf_dir / "voiceinput-volcengine.conf"
        self.assertTrue(main_conf.is_file())
        self.assertTrue(volc_conf.is_file())
        self.assertEqual(main_conf.stat().st_mode & 0o777, 0o644)
        self.assertEqual(volc_conf.stat().st_mode & 0o777, 0o600)
        text = volc_conf.read_text(encoding="utf-8")
        self.assertIn(f"ApiKey={SECRET}", text)
        self.assertIn("AuthMode=api_key", text)
        self.assertIn("Endpoint=wss://", text)

        kept = self.run_installer(
            "--config-only", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY="different-secret"),
        )
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertIn(SECRET, volc_conf.read_text(encoding="utf-8"))
        self.assertNotIn("different-secret", kept.stdout + kept.stderr)

        forced = self.run_installer(
            "--config-only", "--force-config", "--home", str(self.home),
            env=self.env(
                FREETV_VOLC_AUTH_MODE="app_access_key",
                FREETV_VOLC_APP_KEY=SECRET,
                FREETV_VOLC_ACCESS_KEY="synthetic-access-key",
            ),
        )
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assert_no_secret(forced)
        self.assertNotIn("synthetic-access-key", forced.stdout + forced.stderr)
        text = volc_conf.read_text(encoding="utf-8")
        self.assertIn(f"AppKey={SECRET}", text)
        self.assertIn("AccessKey=synthetic-access-key", text)
        self.assertEqual(volc_conf.stat().st_mode & 0o777, 0o600)

    def test_validate_config_ok_with_env_and_config_credentials(self) -> None:
        self.run_installer(
            "--config-only", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        with_env = self.run_installer(
            "--validate-config", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        self.assertEqual(with_env.returncode, 0, with_env.stderr)
        self.assert_no_secret(with_env)
        self.assertIn("status=ok", with_env.stdout)
        self.assertIn("active_backend=volcengine", with_env.stdout)
        self.assertIn("active_backend_valid=ok", with_env.stdout)
        self.assertIn("endpoint=present", with_env.stdout)
        self.assertIn("endpoint_valid=ok", with_env.stdout)
        self.assertIn("auth_mode=api_key", with_env.stdout)
        self.assertIn("auth_mode_valid=ok", with_env.stdout)
        self.assertIn("credential_env=present", with_env.stdout)
        self.assertIn("credential_file=present", with_env.stdout)
        self.assertIn("credentials=ok", with_env.stdout)
        self.assertIn("credential_source=env", with_env.stdout)
        self.assertIn("permissions=ok", with_env.stdout)
        self.assertIn("volc_mode=600", with_env.stdout)

        from_config = self.run_installer(
            "--validate-config", "--home", str(self.home), env=self.env()
        )
        self.assertEqual(from_config.returncode, 0, from_config.stderr)
        self.assert_no_secret(from_config)
        self.assertIn("credentials=ok", from_config.stdout)
        self.assertIn("credential_source=config", from_config.stdout)
        self.assertIn("credential_env=missing", from_config.stdout)
        self.assertIn("WARN:", from_config.stderr)

    def test_validate_config_failures_use_exit_4_and_do_not_leak(self) -> None:
        missing = self.run_installer("--validate-config", "--home", str(self.home))
        self.assertEqual(missing.returncode, 4, missing.stderr)
        self.assertIn("status=invalid", missing.stdout)
        self.assertIn("main_conf=missing", missing.stdout)
        self.assertIn("ISSUE:", missing.stderr)

        self.run_installer(
            "--config-only", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=""),
        )
        no_creds = self.run_installer("--validate-config", "--home", str(self.home))
        self.assertEqual(no_creds.returncode, 4, no_creds.stderr)
        self.assertIn("credentials=missing", no_creds.stdout)
        self.assertIn("credential_source=none", no_creds.stdout)

        conf_dir = self.home / ".config" / "fcitx5" / "conf"
        (conf_dir / "voiceinput-volcengine.conf").chmod(0o644)
        self.run_installer(
            "--config-only", "--force-config", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        (conf_dir / "voiceinput-volcengine.conf").chmod(0o644)
        bad_perms = self.run_installer(
            "--validate-config", "--home", str(self.home),
            env=self.env(FREETV_VOLC_API_KEY=SECRET),
        )
        self.assertEqual(bad_perms.returncode, 4, bad_perms.stderr)
        self.assert_no_secret(bad_perms)
        self.assertIn("permissions=bad", bad_perms.stdout)
        self.assertIn("volc_mode=644", bad_perms.stdout)

        volc = conf_dir / "voiceinput-volcengine.conf"
        volc.chmod(0o600)
        volc.write_text(
            "Endpoint=http://bad.invalid\nAuthMode=weird\nApiKey=" + SECRET + "\n",
            encoding="utf-8",
        )
        volc.chmod(0o600)
        (conf_dir / "voiceinput.conf").write_text("ActiveBackend=sherpa\n", encoding="utf-8")
        bad_fields = self.run_installer(
            "--validate-config", "--home", str(self.home), env=self.env()
        )
        self.assertEqual(bad_fields.returncode, 4, bad_fields.stderr)
        self.assert_no_secret(bad_fields)
        self.assertIn("active_backend_valid=invalid", bad_fields.stdout)
        self.assertIn("endpoint_valid=invalid", bad_fields.stdout)
        self.assertIn("auth_mode_valid=invalid", bad_fields.stdout)

    def test_dry_run_install_selects_amd64_deb_from_release(self) -> None:
        release = {"assets": self.assets(
            "fcitx5-voice-input_0.8.0_amd64.deb",
            "fcitx5-voice-input_0.8.0_arm64.deb",
        )}
        result = self.run_installer(
            "--install", "--dry-run", "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="x86_64", FAKE_RELEASE_JSON=json.dumps(release)),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plan: download fcitx5-voice-input_0.8.0_amd64.deb", result.stdout)
        self.assertIn("apt-get install -y ./fcitx5-voice-input_0.8.0_amd64.deb", result.stdout)
        self.assertNotIn("arm64", result.stdout)
        self.assertIn("--validate-config", result.stdout)
        calls = self.log_calls(self.curl_log)
        self.assertEqual(len(calls), 1)
        self.assertTrue(any("application/vnd.github+json" in arg for arg in calls[0]))
        self.assertFalse(self.apt_log.exists())
        self.assertFalse((self.home / ".config").exists())

    def test_dry_run_install_selects_future_arm64_deb_zero_compile(self) -> None:
        release = {"assets": self.assets(
            "fcitx5-voice-input_0.8.0_amd64.deb",
            "fcitx5-voice-input_0.8.0_arm64.deb",
        )}
        result = self.run_installer(
            "--install", "--dry-run", "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="aarch64", FAKE_RELEASE_JSON=json.dumps(release)),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("arch=arm64", result.stdout)
        self.assertIn("plan: download fcitx5-voice-input_0.8.0_arm64.deb", result.stdout)
        self.assertIn("apt-get install -y ./fcitx5-voice-input_0.8.0_arm64.deb", result.stdout)
        self.assertNotIn("--build-from-source", result.stdout)

    def test_dry_run_arm64_without_upstream_deb_prints_fallback(self) -> None:
        release = {"assets": self.assets("fcitx5-voice-input_0.8.0_amd64.deb")}
        result = self.run_installer(
            "--install", "--dry-run", "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="aarch64", FAKE_RELEASE_JSON=json.dumps(release)),
        )
        self.assertEqual(result.returncode, 3, result.stdout)
        self.assertIn("Ubuntu", result.stderr)
        self.assertIn("apt", result.stderr)
        self.assertIn("v0.8.0", result.stderr)
        self.assertIn("amd64", result.stderr)
        self.assertIn("arm64", result.stderr)
        self.assertIn("--build-from-source", result.stderr)
        self.assertIn("--deb", result.stderr)
        self.assertIn("--dry-run", result.stderr)
        self.assertIn("onnxruntime-linux-aarch64-1.28.0.tgz", result.stderr)
        self.assertFalse(self.apt_log.exists())
        self.assertFalse((self.home / ".config").exists())

    def test_build_from_source_dry_run_plan_for_arm64(self) -> None:
        result = self.run_installer(
            "--build-from-source", "--dry-run", "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="aarch64"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dry-run: --build-from-source plan", result.stdout)
        self.assertIn("arch=arm64", result.stdout)
        self.assertIn("onnxruntime-linux-aarch64-1.28.0.tgz", result.stdout)
        self.assertIn("ONNX Runtime", result.stdout)
        self.assertIn("apt-get install -y", result.stdout)
        self.assertIn("cmake -S", result.stdout)
        self.assertIn("cmake --build", result.stdout)
        self.assertIn("dpkg-deb", result.stdout)
        self.assertIn("fcitx5-voice-input_0.8.0_arm64.deb", result.stdout)
        self.assertIn("validate-config", result.stdout)
        self.assertFalse(self.curl_log.exists())
        self.assertFalse(self.apt_log.exists())
        self.assertFalse((self.home / ".config").exists())

    def test_dry_run_deb_local_and_url(self) -> None:
        deb = self.root / "synthetic_arm64.deb"
        deb.write_bytes(b"fake-deb")
        local = self.run_installer(
            "--install", "--dry-run", "--deb", str(deb), "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="aarch64"),
        )
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertIn("apt-get install -y ./synthetic_arm64.deb", local.stdout)
        self.assertIn(str(deb), local.stdout)
        self.assertFalse(self.curl_log.exists())

        url = "https://example.invalid/fcitx5-voice-input_0.8.0_arm64.deb"
        remote = self.run_installer(
            "--install", "--dry-run", "--deb", url, "--home", str(self.home),
            env=self.env(FAKE_UNAME_M="aarch64"),
        )
        self.assertEqual(remote.returncode, 0, remote.stderr)
        self.assertIn(f"plan: download DEB from {url}", remote.stdout)
        self.assertIn("apt-get install -y ./fcitx5-voice-input_0.8.0_arm64.deb", remote.stdout)
        self.assertFalse(self.curl_log.exists())

    def test_actual_install_with_local_deb_and_future_arm64_release_deb(self) -> None:
        self.add_fcitx5()
        deb = self.root / "local-arm64.deb"
        deb.write_bytes(b"fake-deb")
        plugin = self.plugin_path()
        env = self.env(
            FAKE_UNAME_M="aarch64",
            FREETV_VOLC_API_KEY=SECRET,
            FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH=str(plugin),
            FAKE_PLUGIN_TARGET=str(plugin),
        )
        result = self.run_installer(
            "--install", "--deb", str(deb), "--home", str(self.home),
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_no_secret(result)
        self.assertIn(f"voice-input plugin installed: {plugin}", result.stdout)
        self.assertTrue(plugin.is_file())
        calls = self.log_calls(self.apt_log)
        self.assertEqual(calls, [["install", "-y", "./local-arm64.deb"]])
        volc_conf = self.home / ".config" / "fcitx5" / "conf" / "voiceinput-volcengine.conf"
        self.assertEqual(volc_conf.stat().st_mode & 0o777, 0o600)

        self.apt_log.unlink()
        self.curl_log.unlink(missing_ok=True)
        plugin.unlink()
        release = {"assets": self.assets("fcitx5-voice-input_0.8.0_arm64.deb")}
        release_env = self.env(
            FAKE_UNAME_M="aarch64",
            FREETV_VOLC_API_KEY=SECRET,
            FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH=str(plugin),
            FAKE_PLUGIN_TARGET=str(plugin),
            FAKE_RELEASE_JSON=json.dumps(release),
        )
        installed = self.run_installer("--install", "--home", str(self.home), env=release_env)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assert_no_secret(installed)
        self.assertTrue(plugin.is_file())
        curl_calls = self.log_calls(self.curl_log)
        self.assertEqual(len(curl_calls), 2)
        self.assertTrue(any(call[-1].endswith("_arm64.deb") for call in curl_calls))
        self.assertEqual(
            self.log_calls(self.apt_log),
            [["install", "-y", "./fcitx5-voice-input_0.8.0_arm64.deb"]],
        )


if __name__ == "__main__":
    unittest.main()
