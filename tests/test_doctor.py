from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from freetv import doctor

ROOT = Path(__file__).resolve().parents[1]


def _options(**overrides: object) -> types.SimpleNamespace:
    values = {
        "kodi_url": "http://127.0.0.1:8080/jsonrpc",
        "web_url": "http://127.0.0.1:8090",
        "timeout": 1.0,
    }
    values.update(overrides)
    return types.SimpleNamespace(**values)


def _fake_which(mapping: dict[str, str | None]):
    def which(name: str) -> str | None:
        return mapping.get(name)

    return which


def _fake_http(url: str, payload: dict | None = None, timeout: float = 2.0):
    if payload is not None and payload.get("method") == "JSONRPC.Ping":
        return 200, {"jsonrpc": "2.0", "id": "doctor", "result": "pong"}
    if url.endswith("/api/status"):
        return 200, {"ok": True, "planner": "scripted"}
    if url.endswith("/System/Info/Public"):
        return 200, {"Version": "10.9.0"}
    raise AssertionError(f"unexpected URL: {url}")


def _fake_run(argv: list[str], **kwargs: object) -> types.SimpleNamespace:
    if "fcitx5" in argv[0]:
        return types.SimpleNamespace(returncode=0, stdout="fcitx5 5.1.7\n", stderr="")
    if "systemctl" in argv[0]:
        return types.SimpleNamespace(returncode=0, stdout="active\nactive\n", stderr="")
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")


class DoctorTests(unittest.TestCase):
    def test_all_checks_ok_without_leaking_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            env = {
                "HOME": home,
                "FREETV_ASR_BACKEND": "command",
                "FREETV_ASR_COMMAND": "python3 /tmp/freetv/tests/fake_asr.py",
                "FREETV_TTS_BACKEND": "auto",
                "FREETV_JELLYFIN_URL": "http://127.0.0.1:8096",
                "FREETV_JELLYFIN_API_KEY": "super-secret-jellyfin-key",
            }
            with mock.patch.object(doctor, "_http_json", side_effect=_fake_http), \
                mock.patch.object(
                    doctor.shutil, "which",
                    side_effect=_fake_which({
                        "python3": "/usr/bin/python3",
                        "espeak-ng": "/usr/bin/espeak-ng",
                        "fcitx5": "/usr/bin/fcitx5",
                        "systemctl": "/usr/bin/systemctl",
                    }),
                ), \
                mock.patch.object(doctor.subprocess, "run", side_effect=_fake_run), \
                mock.patch.object(doctor, "_find_plugin", return_value="/usr/lib/fcitx5/voice-input-addon.so"):
                report = doctor.run_doctor(_options(), env=env)
        self.assertTrue(report["ok"], report)
        by_name = {check["name"]: check for check in report["checks"]}
        self.assertEqual(
            set(by_name),
            {"kodi", "web", "jellyfin", "tts", "asr", "fcitx5", "systemd", "orca", "pi", "magpie", "agent_stack",
             "mcp_server", "retroarch", "retroarch_cores"},
        )
        for name in ("kodi", "web", "jellyfin", "tts", "asr", "fcitx5", "systemd"):
            self.assertEqual(by_name[name]["status"], "ok", by_name[name])
        for name in ("orca", "pi", "magpie", "agent_stack"):
            self.assertEqual(by_name[name]["status"], "warn", by_name[name])
            self.assertFalse(by_name[name]["available"])
        self.assertEqual(by_name["agent_stack"]["architecture"], "stack")
        self.assertEqual(by_name["agent_stack"]["effective_chain"], ["rules"])
        self.assertIn("PI_UNAVAILABLE", by_name["agent_stack"]["degrade_reason"])
        self.assertEqual(set(by_name["agent_stack"]["layers"]), {"magpie", "pi", "orca"})
        self.assertIn("Magpie 模型网关层", by_name["magpie"]["detail"])
        self.assertIn("Pi Agent 运行时层", by_name["pi"]["detail"])
        self.assertIn("Orca 包装/编排层", by_name["orca"]["detail"])
        self.assertIn("端到端组合就绪度", by_name["agent_stack"]["detail"])
        self.assertEqual(by_name["mcp_server"]["status"], "ok", by_name["mcp_server"])
        self.assertGreater(by_name["mcp_server"]["tool_count"], 0)
        self.assertTrue(by_name["fcitx5"]["installed"])
        self.assertEqual(by_name["fcitx5"]["version"], "fcitx5 5.1.7")
        self.assertEqual(by_name["retroarch"]["status"], "warn", by_name["retroarch"])
        self.assertFalse(by_name["retroarch"]["installed"])
        self.assertEqual(by_name["retroarch_cores"]["status"], "warn", by_name["retroarch_cores"])
        self.assertIn("planner=scripted", by_name["web"]["detail"])
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("super-secret-jellyfin-key", serialized)
        lines = doctor.format_report(report)
        self.assertEqual(lines[0], "ok: true")
        self.assertTrue(any("[OK] kodi" in line for line in lines))
        self.assertTrue(any("Magpie 模型网关层" in line for line in lines))
        self.assertTrue(any("Pi Agent 运行时层" in line for line in lines))
        self.assertTrue(any("Orca 包装/编排层" in line for line in lines))
        self.assertTrue(any("端到端组合就绪度" in line for line in lines))

    def test_critical_failures_make_report_not_ok(self) -> None:
        def failing_http(url: str, payload: dict | None = None, timeout: float = 2.0):
            raise OSError("connection refused")

        env = {
            "HOME": "/nonexistent",
            "FREETV_ASR_BACKEND": "command",
            "FREETV_ASR_COMMAND": "definitely-missing-asr-binary {wav}",
            "FREETV_TTS_BACKEND": "auto",
            "FREETV_JELLYFIN_URL": "http://127.0.0.1:8096",
            "FREETV_JELLYFIN_API_KEY": "key-value-secret",
        }
        with mock.patch.object(doctor, "_http_json", side_effect=failing_http), \
            mock.patch.object(
                doctor.shutil, "which",
                side_effect=_fake_which({"systemctl": "/usr/bin/systemctl"}),
            ), \
            mock.patch.object(
                doctor.subprocess, "run",
                return_value=types.SimpleNamespace(returncode=4, stdout="inactive\ninactive\n", stderr=""),
            ), \
            mock.patch.object(doctor, "_find_plugin", return_value=None):
            report = doctor.run_doctor(_options(), env=env)
        self.assertFalse(report["ok"])
        by_name = {check["name"]: check for check in report["checks"]}
        self.assertEqual(by_name["kodi"]["status"], "fail")
        self.assertEqual(by_name["web"]["status"], "fail")
        self.assertEqual(by_name["asr"]["status"], "fail")
        self.assertEqual(by_name["systemd"]["status"], "fail")
        self.assertEqual(by_name["jellyfin"]["status"], "warn")
        self.assertEqual(by_name["fcitx5"]["status"], "warn")
        self.assertEqual(by_name["tts"]["status"], "warn")
        self.assertNotIn("key-value-secret", json.dumps(report, ensure_ascii=False))

    def test_optional_failures_do_not_fail_overall_report(self) -> None:
        env = {
            "HOME": "/nonexistent",
            "FREETV_ASR_BACKEND": "none",
            "FREETV_TTS_BACKEND": "none",
            "FREETV_JELLYFIN_URL": "",
            "FREETV_JELLYFIN_API_KEY": "",
        }
        with mock.patch.object(doctor, "_http_json", side_effect=_fake_http), \
            mock.patch.object(doctor.shutil, "which", side_effect=_fake_which({})), \
            mock.patch.object(doctor, "_find_plugin", return_value=None):
            report = doctor.run_doctor(_options(), env=env)
        self.assertTrue(report["ok"], report)
        by_name = {check["name"]: check for check in report["checks"]}
        self.assertEqual(by_name["asr"]["status"], "skipped")
        self.assertEqual(by_name["tts"]["status"], "skipped")
        self.assertEqual(by_name["jellyfin"]["status"], "skipped")
        self.assertEqual(by_name["fcitx5"]["status"], "warn")
        self.assertEqual(by_name["systemd"]["status"], "skipped")

    def test_auto_asr_detects_binaries_and_reports_missing(self) -> None:
        with mock.patch.object(
            doctor.shutil, "which", side_effect=_fake_which({"whisper-cli": "/usr/bin/whisper-cli"})
        ):
            found = doctor.check_asr({"FREETV_ASR_BACKEND": "auto"})
        self.assertEqual(found["status"], "ok")
        self.assertEqual(found["backend"], "whisper-cli")
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            missing = doctor.check_asr({"FREETV_ASR_BACKEND": "auto"})
        self.assertEqual(missing["status"], "fail")
        self.assertTrue(missing["critical"])

    def test_cli_doctor_json_and_nonzero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ)
            env.update({
                "HOME": home,
                "FREETV_ASR_BACKEND": "none",
                "FREETV_TTS_BACKEND": "none",
                "FREETV_JELLYFIN_URL": "",
                "FREETV_JELLYFIN_API_KEY": "",
            })
            result = subprocess.run(
                [
                    sys.executable, "-m", "freetv",
                    "--kodi-url", "http://127.0.0.1:1/jsonrpc",
                    "doctor", "--json",
                    "--web-url", "http://127.0.0.1:1",
                    "--timeout", "0.3",
                ],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=15, check=False,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertFalse(report["ok"])
            names = {check["name"] for check in report["checks"]}
            self.assertEqual(names, {"kodi", "web", "jellyfin", "tts", "asr", "fcitx5", "systemd", "orca", "pi", "magpie", "agent_stack", "mcp_server", "retroarch", "retroarch_cores"})
            by_name = {check["name"]: check for check in report["checks"]}
            self.assertEqual(by_name["kodi"]["status"], "fail")
            self.assertEqual(by_name["web"]["status"], "fail")

    def test_cli_doctor_help(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "freetv", "doctor", "--help"],
            cwd=ROOT, capture_output=True, text=True, timeout=10, check=True,
        )
        self.assertIn("--json", result.stdout)
        self.assertIn("--web-url", result.stdout)


if __name__ == "__main__":
    unittest.main()
