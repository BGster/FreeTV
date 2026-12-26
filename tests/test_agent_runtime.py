from __future__ import annotations

import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from freetv.agent_runtime import (
    AgentRuntime,
    MagpiePlanner,
    PiPlanner,
    probe_backend,
    probe_magpie,
    probe_mcp_server,
    probe_orca,
    probe_pi,
    probe_rules,
)
from freetv.linux_planner import LinuxScriptedPlanner
from freetv.manifest import ToolManifest
from freetv.planner import PlannerError
from freetv.web import WebRemote, make_server
from tests.test_linux import LINUX_MANIFEST, LinuxGatewayTestCase

ROOT = Path(__file__).resolve().parents[1]
FAKE_ORCA = ROOT / "tests" / "fake_orca.py"

FAKE_PI_SCRIPT = """#!/usr/bin/env python3
import json, os, sys, time
if "--version" in sys.argv:
    print("fake-pi 1.2.3")
    raise SystemExit(0)
if os.environ.get("FAKE_PI_SLEEP"):
    time.sleep(float(os.environ["FAKE_PI_SLEEP"]))
config_path = sys.argv[sys.argv.index("--mcp-config") + 1]
agent_dir = sys.argv[sys.argv.index("--agent-dir") + 1]
assert os.path.isdir(agent_dir), agent_dir
config = json.load(open(config_path, encoding="utf-8"))
assert "freetv" in config["mcpServers"], config
plan = {
    "kind": "launch",
    "calls": [{"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "home"}}],
    "message": "已通过 Pi 打开 Kodi",
}
print(json.dumps(plan, ensure_ascii=False))
"""

FAKE_MAGPIE_SCRIPT = """#!/usr/bin/env python3
import sys
print("fake-magpie 0.9.0")
"""


def _write_executable(path: Path, content: str) -> str:
    content = content.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


class ProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_rules_and_mcp_server_are_always_available(self) -> None:
        rules = probe_rules()
        self.assertTrue(rules["available"])
        self.assertTrue(rules["installed"])
        server = probe_mcp_server(ToolManifest(LINUX_MANIFEST))
        self.assertTrue(server["available"])
        self.assertGreater(server["tool_count"], 0)

    def test_pi_probe_requires_binary_and_credentials(self) -> None:
        env = {"HOME": str(self.root), "PATH": "/nonexistent", "FREETV_PI_MODEL": ""}
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            missing = probe_pi(env)
        self.assertFalse(missing["available"])
        self.assertFalse(missing["installed"])
        script = _write_executable(self.root / "pi", FAKE_PI_SCRIPT)
        env["FREETV_PI_COMMAND"] = script
        unconfigured = probe_pi(env)
        self.assertTrue(unconfigured["installed"])
        self.assertFalse(unconfigured["available"])
        self.assertFalse(unconfigured["configured"])
        env["FREETV_PI_MODEL"] = "test-model"
        ready = probe_pi(env)
        self.assertTrue(ready["available"])
        self.assertEqual(ready["version"], "fake-pi 1.2.3")
        self.assertEqual(ready["path"], script)

    def test_orca_probe_detects_runner_and_missing_cli(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            missing = probe_orca({"PATH": "/nonexistent", "HOME": str(self.root)})
            self.assertFalse(missing["available"])
            self.assertFalse(missing["installed"])
            runner = _write_executable(self.root / "fake-runner", "#!/bin/sh\necho fake-runner 2.0\n")
            ready = probe_orca({"PATH": "/nonexistent", "HOME": str(self.root), "FREETV_ORCA_COMMAND": runner})
            self.assertTrue(ready["available"])
            self.assertTrue(ready["installed"])
            self.assertEqual(ready["version"], "fake-runner 2.0")
            cli_only = probe_orca({"PATH": "/nonexistent", "HOME": str(self.root), "FREETV_ORCA_CLI": runner})
        self.assertTrue(cli_only["installed"])
        self.assertFalse(cli_only["available"])
        self.assertIn("runner is missing", cli_only["detail"])

    def test_magpie_probe_requires_model_and_reachable_gateway(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            missing = probe_magpie({"PATH": "/nonexistent", "HOME": str(self.root)})
        self.assertFalse(missing["installed"])
        script = _write_executable(self.root / "magpie", FAKE_MAGPIE_SCRIPT)
        env = {
            "PATH": "/nonexistent", "HOME": str(self.root),
            "FREETV_MAGPIE_COMMAND": script,
        }
        no_model = probe_magpie(env)
        self.assertTrue(no_model["installed"])
        self.assertFalse(no_model["available"])
        env["FREETV_MAGPIE_MODEL"] = "local-model"
        with mock.patch("freetv.agent_runtime._gateway_health", return_value=(False, "gateway unreachable")):
            down = probe_magpie(env)
        self.assertFalse(down["available"])
        self.assertIn("gateway unreachable", down["detail"])
        with mock.patch("freetv.agent_runtime._gateway_health", return_value=(True, "gateway reachable (HTTP 200)")):
            ready = probe_magpie(env)
        self.assertTrue(ready["available"])
        self.assertEqual(ready["version"], "fake-magpie 0.9.0")
        self.assertEqual(ready["gateway"], "http://127.0.0.1:3425/v1")

    def test_probe_backend_rejects_unknown_name(self) -> None:
        with self.assertRaises(ValueError):
            probe_backend("unknown")


class AgentRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.scripted = LinuxScriptedPlanner()
        self.manifest = ToolManifest(LINUX_MANIFEST)
        self.old_env = os.environ.copy()
        self.addCleanup(self._restore_env)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _restore_env(self) -> None:
        os.environ.clear()
        os.environ.update(self.old_env)

    def runtime(self, env: dict[str, str], **overrides: object) -> AgentRuntime:
        options = {
            "scripted": self.scripted,
            "manifest": self.manifest,
            "backend": "linux",
            "timeout_s": 1.0,
            "env": {"PATH": "/nonexistent", "HOME": str(self.root), **env},
        }
        options.update(overrides)
        return AgentRuntime(self.root, **options)

    def test_auto_falls_back_to_rules_when_no_agent_is_available(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime({}, initial_backend="auto")
            plan = runtime.plan("打开 Kodi", {})
            status = runtime.status()
        self.assertEqual(status["configured_backend"], "auto")
        self.assertEqual(status["active_backend"], "rules")
        self.assertEqual(set(status["backends"]), {"rules", "orca", "pi", "magpie"})
        self.assertGreater(status["mcp_tool_count"], 0)
        self.assertEqual(plan["_planner"], "rules")
        self.assertEqual(plan["_fallback"], "NO_AGENT_RUNTIME")
        self.assertEqual(plan["calls"][0]["tool"], "app.launch")

    def test_auto_selects_pi_and_executes_fake_cli_plan(self) -> None:
        script = _write_executable(self.root / "pi", FAKE_PI_SCRIPT)
        env = {"FREETV_PI_COMMAND": script, "FREETV_PI_MODEL": "test-model"}
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime(env, initial_backend="auto")
            plan = runtime.plan("打开 Kodi", {})
            status = runtime.status()
        self.assertEqual(status["active_backend"], "pi")
        self.assertEqual(plan["_planner"], "pi")
        self.assertIsNone(plan["_fallback"])
        self.assertEqual(plan["message"], "已通过 Pi 打开 Kodi")
        mcp_config = json.loads((self.root / "pi-agent-mcp.json").read_text(encoding="utf-8"))
        server = mcp_config["mcpServers"]["freetv"]
        self.assertIn("mcp", server["args"])
        self.assertIn("--read-only", server["args"])

    def test_pi_timeout_degrades_to_rules_and_surfaces_reason(self) -> None:
        script = _write_executable(self.root / "pi", FAKE_PI_SCRIPT)
        env = {"FREETV_PI_COMMAND": script, "FREETV_PI_MODEL": "test-model", "FAKE_PI_SLEEP": "2"}
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime(env, initial_backend="pi", timeout_s=0.2)
            plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "rules")
        self.assertEqual(plan["_fallback"], "TIMEOUT")

    def test_unavailable_backend_falls_back_or_raises_when_disabled(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime({}, initial_backend="magpie")
            fallback = runtime.plan("打开 Kodi", {})
            strict = self.runtime({}, initial_backend="magpie", fallback_to_scripted=False)
            with self.assertRaises(PlannerError) as caught:
                strict.plan("打开 Kodi", {})
        self.assertEqual(fallback["_planner"], "rules")
        self.assertEqual(fallback["_fallback"], "MAGPIE_UNAVAILABLE")
        self.assertEqual(caught.exception.code, "MAGPIE_UNAVAILABLE")

    def test_orca_backend_uses_existing_planner_and_schema(self) -> None:
        control = self.root / "fake-orca-control.json"
        control.write_text(json.dumps({
            "plan": {"kind": "launch", "calls": [{"tool": "app.launch", "arguments": {"app_id": "kodi"}}]},
        }), encoding="utf-8")
        os.environ["FAKE_ORCA_CONTROL"] = str(control)
        env = {"FREETV_ORCA_COMMAND": f"{sys.executable} {FAKE_ORCA}"}
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime(env, initial_backend="orca")
            plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "orca")
        self.assertEqual(plan["calls"][0]["tool"], "app.launch")

    def test_magpie_gateway_round_trip_and_unhealthy_fallback(self) -> None:
        script = _write_executable(self.root / "magpie", FAKE_MAGPIE_SCRIPT)
        env = {
            "FREETV_MAGPIE_COMMAND": script,
            "FREETV_MAGPIE_MODEL": "local-model",
            "FREETV_MAGPIE_GATEWAY": "http://127.0.0.1:9/v1",
        }
        plan_payload = {
            "kind": "volume",
            "calls": [{"tool": "volume.set", "arguments": {"level": 30}}],
            "message": "音量调到 30",
        }
        completion = {
            "choices": [{"message": {"content": json.dumps(plan_payload, ensure_ascii=False)}}],
        }

        def healthy(url: str, **kwargs: object) -> tuple[int, str]:
            if str(kwargs.get("method", "GET")) == "GET":
                return 200, json.dumps({"data": [{"id": "local-model"}]})
            return 200, json.dumps(completion)

        with mock.patch("freetv.agent_runtime._which", return_value=None), \
            mock.patch("freetv.agent_runtime._http_request", side_effect=healthy):
            runtime = self.runtime(env, initial_backend="magpie")
            plan = runtime.plan("音量调到 30", {})
        self.assertEqual(plan["_planner"], "magpie")
        self.assertEqual(plan["calls"][0]["tool"], "volume.set")

        def unreachable(url: str, **kwargs: object) -> tuple[int, str]:
            raise OSError("connection refused")

        with mock.patch("freetv.agent_runtime._which", return_value=None), \
            mock.patch("freetv.agent_runtime._http_request", side_effect=unreachable):
            degraded = self.runtime(env, initial_backend="magpie").plan("打开 Kodi", {})
        self.assertEqual(degraded["_planner"], "rules")
        self.assertEqual(degraded["_fallback"], "MAGPIE_UNAVAILABLE")

    def test_switch_persists_to_agent_config_and_validates(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            runtime = self.runtime({})
            status = runtime.set_backend("pi")
            self.assertEqual(status["configured_backend"], "pi")
            config = json.loads((self.root / "agent-config.json").read_text(encoding="utf-8"))
            reloaded = self.runtime({}).status()
            self.assertEqual(reloaded["configured_backend"], "pi")
            runtime.set_backend("rules")
            final = self.runtime({}).status()
            with self.assertRaises(ValueError):
                runtime.set_backend("bogus")
        self.assertEqual(config["backend"], "pi")
        self.assertEqual(final["configured_backend"], "rules")
        self.assertIn("updated_at", config)

    def test_pi_planner_missing_credentials_raises_unavailable(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            planner = PiPlanner(
                self.root, timeout_s=0.5, scripted=self.scripted,
                manifest=self.manifest, backend="linux",
                env={"PATH": "/nonexistent", "HOME": str(self.root)},
            )
            with self.assertRaises(PlannerError) as caught:
                planner.plan("打开 Kodi", {})
        self.assertEqual(caught.exception.code, "PI_UNAVAILABLE")

    def test_magpie_planner_rejects_malformed_gateway_response(self) -> None:
        script = _write_executable(self.root / "magpie", FAKE_MAGPIE_SCRIPT)
        planner = MagpiePlanner(
            self.root, timeout_s=1.0, scripted=self.scripted,
            manifest=self.manifest, backend="linux",
            env={
                "FREETV_MAGPIE_COMMAND": script, "FREETV_MAGPIE_MODEL": "m",
                "FREETV_MAGPIE_GATEWAY": "http://127.0.0.1:9/v1",
            },
        )
        with mock.patch("freetv.agent_runtime._http_request", return_value=(200, json.dumps({"choices": []}))), \
            self.assertRaises(PlannerError) as caught:
            planner.plan("打开 Kodi", {})
        self.assertEqual(caught.exception.code, "PLANNER_INVALID_RESPONSE")


class AgentWebApiTests(LinuxGatewayTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.old_backend = os.environ.pop("FREETV_AGENT_BACKEND", None)
        agent = AgentRuntime(
            self.state_dir, scripted=LinuxScriptedPlanner(),
            manifest=ToolManifest(LINUX_MANIFEST), backend="linux",
            env={"PATH": "/nonexistent", "HOME": str(self.state_dir / "home")},
            initial_backend="rules",
        )
        self.remote = WebRemote(self.gateway, self.state_dir / "audit.jsonl", agent=agent)
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        if self.old_backend is not None:
            os.environ["FREETV_AGENT_BACKEND"] = self.old_backend
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def request(self, path: str, payload: dict | None = None) -> tuple[int, Any]:
        data = None if payload is None else json.dumps(payload).encode()
        parts = urlsplit(self.base + path)
        connection = http.client.HTTPConnection(parts.hostname or "127.0.0.1", parts.port or 80, timeout=5)
        headers = {"Content-Type": "application/json"} if data else {}
        try:
            connection.request("POST" if data else "GET", parts.path, body=data, headers=headers)
            response = connection.getresponse()
            body = response.read().decode()
            status = response.status
            content_type = response.getheader("Content-Type") or ""
        finally:
            connection.close()
        if "json" in content_type:
            return status, json.loads(body)
        return status, body

    def test_agent_status_and_backend_switch_affect_commands(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            status_code, status = self.request("/api/agent/status")
            self.assertEqual(status_code, 200)
            self.assertEqual(status["configured_backend"], "rules")
            self.assertEqual(status["active_backend"], "rules")
            self.assertEqual(set(status["backends"]), {"rules", "orca", "pi", "magpie"})
            self.assertGreater(status["mcp_tool_count"], 0)

            code, switched = self.request("/api/agent/backend", {"backend": "pi"})
            self.assertEqual(code, 200)
            self.assertEqual(switched["configured_backend"], "pi")
            self.assertTrue((self.state_dir / "agent-config.json").is_file())

            code, command = self.request("/api/command", {"text": "打开 Kodi", "session_id": "web-agent"})
            self.assertEqual(code, 200)
            self.assertTrue(command["ok"], command)
            self.assertEqual(command["planner"]["used"], "rules")
            self.assertEqual(command["planner"]["fallback_reason"], "PI_UNAVAILABLE")

            code, back = self.request("/api/agent/backend", {"backend": "rules"})
            self.assertEqual(code, 200)
            self.assertEqual(back["active_backend"], "rules")
            code, command = self.request("/api/command", {"text": "打开 Kodi", "session_id": "web-agent"})
            self.assertEqual(code, 200)
            self.assertTrue(command["ok"], command)
            self.assertEqual(command["planner"]["used"], "rules")
            self.assertIsNone(command["planner"]["fallback_reason"])

            code, error = self.request("/api/agent/backend", {"backend": "bogus"})
            self.assertEqual(code, 400)
            self.assertFalse(error["ok"])

    def test_page_exposes_agent_backend_controls(self) -> None:
        code, page = self.request("/")
        self.assertEqual(code, 200)
        combined = page + (ROOT / "freetv" / "static" / "console.js").read_text(encoding="utf-8")
        for marker in ("agentPill", "agentBackend", "agentTrace", "Pi Agent", "Magpie", "/api/agent/status"):
            self.assertIn(marker, combined)


if __name__ == "__main__":
    unittest.main()
