from __future__ import annotations

import http.client
import json
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from freetv.agent_runtime import (
    AgentRuntime,
    MagpieLayer,
    OrcaWrapperLayer,
    PiRuntimeLayer,
    build_stack_trace,
    inspect_stack,
    probe_agent_stack,
    resolve_stack,
)
from freetv.linux_planner import LinuxScriptedPlanner
from freetv.manifest import ToolManifest
from freetv.planner import PlannerError
from freetv.web import WebRemote, make_server
from tests.test_linux import LINUX_MANIFEST, LinuxGatewayTestCase

ROOT = Path(__file__).resolve().parents[1]

FAKE_MAGPIE_SCRIPT = """#!/usr/bin/env python3
import sys
print("fake-magpie 1.0.0")
"""

FAKE_STACK_PI_SCRIPT = """#!/usr/bin/env python3
import json, os, sys, time, urllib.request
if "--version" in sys.argv:
    print("fake-stack-pi 2.0.0")
    raise SystemExit(0)
if os.environ.get("FAKE_PI_SLEEP"):
    time.sleep(float(os.environ["FAKE_PI_SLEEP"]))
args = sys.argv[1:]
agent_dir = args[args.index("--agent-dir") + 1]
mcp_path = args[args.index("--mcp-config") + 1]
mcp = json.load(open(mcp_path, encoding="utf-8"))
assert "freetv" in mcp["mcpServers"], mcp
models_path = os.path.join(agent_dir, "models.json")
record = {
    "argv": args, "agent_dir": agent_dir, "mcp_path": mcp_path,
    "has_models": os.path.exists(models_path), "prompt": args[-1] if args else "",
    "mcp_tools": sorted(mcp["mcpServers"].keys()),
}
if os.path.exists(models_path):
    models = json.load(open(models_path, encoding="utf-8"))
    provider = models["providers"]["magpie"]
    record["provider"] = provider
    expected = os.environ.get("EXPECTED_GATEWAY")
    if expected:
        assert provider["baseUrl"] == expected, (provider, expected)
    request = urllib.request.Request(
        provider["baseUrl"].rstrip("/") + "/chat/completions",
        data=json.dumps({
            "model": provider["models"][0]["id"],
            "messages": [{"role": "user", "content": args[-1]}],
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        payload = json.load(response)
    record["gateway_called"] = True
    plan = json.loads(payload["choices"][0]["message"]["content"])
else:
    plan = {
        "kind": "launch",
        "calls": [{"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "home"}}],
        "message": "已通过 Pi 原生凭据打开 Kodi",
    }
record_path = os.environ.get("PI_TEST_RECORD")
if record_path:
    with open(record_path, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False)
if os.environ.get("FAKE_PI_OUTPUT") == "malformed":
    print("this is not pi json")
    raise SystemExit(0)
print(json.dumps({
    "type": "message_end",
    "message": {"role": "assistant", "content": [{"type": "text", "text": json.dumps(plan, ensure_ascii=False)}]},
}, ensure_ascii=False))
"""


def _write_executable(path: Path, content: str) -> str:
    content = content.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


class MagpieGatewayStub:
    def __init__(self, plan: dict[str, Any] | None = None) -> None:
        self.plan = plan or {
            "kind": "launch",
            "calls": [{"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "home"}}],
            "message": "已通过 Magpie + Pi 打开 Kodi",
        }
        self.requests: list[dict[str, Any]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return None

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                stub.requests.append({"method": "GET", "path": self.path})
                if self.path.rstrip("/") == "/v1/models":
                    self._send(200, {"object": "list", "data": [{"id": "magpie-test"}]})
                elif self.path.rstrip("/") == "/health":
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode() or "{}")
                stub.requests.append({"method": "POST", "path": self.path, "body": payload})
                if self.path.rstrip("/") == "/v1/chat/completions":
                    self._send(200, {
                        "id": "chatcmpl-stub", "object": "chat.completion", "model": "magpie-test",
                        "choices": [{
                            "index": 0,
                            "message": {"role": "assistant", "content": json.dumps(stub.plan, ensure_ascii=False)},
                            "finish_reason": "stop",
                        }],
                    })
                else:
                    self._send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class StackTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.scripted = LinuxScriptedPlanner()
        self.manifest = ToolManifest(LINUX_MANIFEST)
        self.gateway = MagpieGatewayStub()
        self.addCleanup(self.gateway.close)
        self.pi_script = _write_executable(self.root / "pi", FAKE_STACK_PI_SCRIPT)
        self.magpie_script = _write_executable(self.root / "magpie", FAKE_MAGPIE_SCRIPT)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def base_env(self, **extra: str) -> dict[str, str]:
        env = {
            "PATH": "/nonexistent",
            "HOME": str(self.root),
            "FREETV_PI_COMMAND": self.pi_script,
            "FREETV_MAGPIE_COMMAND": self.magpie_script,
            "FREETV_MAGPIE_GATEWAY": self.gateway.base_url,
            "FREETV_MAGPIE_MODEL": "magpie-test",
            "MAGPIE_GATEWAY_KEY": "stub-gateway-key",
            "FREETV_ORCA_WRAPPER_MODE": "direct",
            "EXPECTED_GATEWAY": self.gateway.base_url,
        }
        env.update(extra)
        return env

    def runtime(self, env: dict[str, str], **overrides: object) -> AgentRuntime:
        options = {
            "scripted": self.scripted,
            "manifest": self.manifest,
            "backend": "linux",
            "timeout_s": 5.0,
            "env": env,
            "initial_backend": "stack",
        }
        options.update(overrides)
        return AgentRuntime(self.state, **options)


class StackEndToEndTests(StackTestBase):
    def test_stack_runs_orca_wrapper_pi_runtime_and_magpie_gateway(self) -> None:
        record_path = self.root / "pi-record.json"
        env = self.base_env(PI_TEST_RECORD=str(record_path))
        runtime = self.runtime(env)

        status = runtime.status()
        self.assertEqual(status["architecture"], "stack")
        self.assertEqual(status["configured_backend"], "stack")
        self.assertEqual(status["active_backend"], "pi")
        self.assertEqual(status["effective_chain"], ["orca", "pi", "magpie"])
        self.assertEqual(status["model_source"], "magpie")
        self.assertIsNone(status["degrade_reason"])
        self.assertEqual(set(status["layers"]), {"magpie", "pi", "orca"})
        self.assertTrue(status["layers"]["magpie"]["available"])
        self.assertTrue(status["layers"]["pi"]["ready"])
        self.assertTrue(status["layers"]["orca"]["available"])
        self.assertEqual(set(status["backends"]), {"rules", "orca", "pi", "magpie"})
        self.assertIn("stack", status["available_backends"])

        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "pi")
        self.assertEqual(plan["_fallback"], None)
        self.assertEqual(plan["_effective_chain"], ["orca", "pi", "magpie"])
        self.assertEqual(plan["_model_source"], "magpie")
        self.assertEqual(plan["_orca"]["wrapper"], True)
        self.assertEqual(plan["_orca"]["wrapper_mode"], "direct")
        self.assertEqual(plan["_orca"]["effective_chain"], ["orca", "pi", "magpie"])
        self.assertIsNone(plan["_degrade_reason"])
        trace_layers = [entry["layer"] for entry in plan["_stack_trace"]]
        self.assertEqual(trace_layers, ["orca", "pi", "magpie"])
        self.assertTrue(all(entry["status"] == "ok" for entry in plan["_stack_trace"]))
        self.assertEqual(plan["calls"][0]["tool"], "app.launch")

        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertTrue(record["has_models"])
        self.assertTrue(record["gateway_called"])
        self.assertEqual(record["provider"]["baseUrl"], self.gateway.base_url)
        self.assertEqual(record["provider"]["apiKey"], "${MAGPIE_GATEWAY_KEY}")
        self.assertEqual(record["provider"]["models"][0]["id"], "magpie-test")
        self.assertIn("freetv", record["mcp_tools"])
        self.assertTrue((self.state / "pi-agent" / "models.json").is_file())
        self.assertTrue((self.state / "pi-agent" / "mcp.json").is_file())
        self.assertTrue(record["mcp_path"].endswith("pi-agent/mcp.json"))
        paths = [item["path"] for item in self.gateway.requests]
        self.assertTrue(any(path.rstrip("/") == "/v1/models" for path in paths), paths)
        self.assertTrue(any(path.rstrip("/") == "/v1/chat/completions" for path in paths), paths)

        after = runtime.status()
        self.assertEqual([entry["layer"] for entry in after["stack_trace"]], ["orca", "pi", "magpie"])
        self.assertEqual(after["stack_trace"][1]["model_source"], "magpie")

    def test_layers_probe_and_preview_contract(self) -> None:
        env = self.base_env()
        magpie = MagpieLayer(env).probe()
        self.assertEqual(magpie["role"], "model-gateway")
        self.assertTrue(magpie["available"])
        config = MagpieLayer(env).model_config()
        self.assertIsNotNone(config)
        assert config is not None
        self.assertEqual(config["provider"], "magpie")

        inspected = inspect_stack(env, timeout=2.0)
        self.assertEqual(inspected["architecture"], "stack")
        self.assertEqual(inspected["wrapper"]["resolved_mode"], "direct")
        self.assertEqual(set(inspected["timings_ms"]), {"magpie", "pi", "orca"})

        resolved = resolve_stack(env, "stack", inspected=inspected)
        self.assertEqual(resolved["effective_chain"], ["orca", "pi", "magpie"])
        preview = probe_agent_stack(env, timeout=2.0)
        self.assertEqual(preview["architecture"], "stack")
        self.assertTrue(preview["available"])
        self.assertEqual(preview["effective_chain"], ["orca", "pi", "magpie"])
        self.assertIn("effective_chain=orca -> pi -> magpie", preview["detail"])
        self.assertIsNone(preview["degrade_reason"])

    def test_pi_runtime_writes_models_and_mcp_configs_under_agent_dir(self) -> None:
        env = self.base_env()
        layer = PiRuntimeLayer(self.state, env=env, backend="linux", manifest=self.manifest)
        config = {"provider": "magpie", "base_url": self.gateway.base_url, "api": "openai-completions",
                  "api_key_env": "MAGPIE_GATEWAY_KEY", "model": "magpie-test"}
        prepared = layer.prepare(config)
        models = json.loads((self.state / "pi-agent" / "models.json").read_text(encoding="utf-8"))
        self.assertEqual(models["providers"]["magpie"]["baseUrl"], self.gateway.base_url)
        self.assertEqual(models["providers"]["magpie"]["apiKey"], "${MAGPIE_GATEWAY_KEY}")
        mcp = json.loads(prepared["mcp_config"].read_text(encoding="utf-8"))
        self.assertIn("freetv", mcp["mcpServers"])
        self.assertIn("mcp", mcp["mcpServers"]["freetv"]["args"])
        command = layer.command(prepared, config, prepared["environment"])
        self.assertIn("--mcp-config", command)
        self.assertIn("--agent-dir", command)
        self.assertIn("magpie-test", command)

    def test_orca_wrapper_envelope_and_trace_helper(self) -> None:
        wrapper = OrcaWrapperLayer(self.base_env())
        mode = wrapper.mode()
        self.assertEqual(mode["requested"], "direct")
        self.assertEqual(mode["resolved"], "direct")
        envelope = wrapper.wrap_request("打开 Kodi", {"session_id": "s1"})
        self.assertEqual(envelope["wrapper"], "orca")
        self.assertEqual(envelope["request"]["text"], "打开 Kodi")
        self.assertEqual(envelope["request"]["session"]["session_id"], "s1")
        trace = build_stack_trace(
            {"effective_chain": ["orca", "pi", "magpie"], "model_source": "magpie",
             "wrapper_mode": "direct", "timings_ms": {"orca": 1.0, "pi": 2.0, "magpie": 3.0}},
            pi_duration_ms=4.0,
        )
        self.assertEqual([entry["status"] for entry in trace], ["ok", "ok", "ok"])
        self.assertEqual(trace[1]["duration_ms"], 4.0)


class StackDegradeMatrixTests(StackTestBase):
    def test_magpie_down_falls_back_to_pi_native_credentials(self) -> None:
        source = self.root / "native-agent"
        source.mkdir()
        (source / "auth.json").write_text(json.dumps({"openai": {"type": "api_key", "key": "native"}}), encoding="utf-8")
        record_path = self.root / "native-record.json"
        env = self.base_env(
            FREETV_MAGPIE_GATEWAY="http://127.0.0.1:9/v1",
            FREETV_PI_MODEL="native-model",
            FREETV_PI_API_KEY="native-key",
            FREETV_PI_SOURCE_AGENT_DIR=str(source),
            PI_TEST_RECORD=str(record_path),
        )
        env.pop("FREETV_MAGPIE_MODEL", None)
        runtime = self.runtime(env)
        status = runtime.status()
        self.assertEqual(status["architecture"], "stack")
        self.assertEqual(status["active_backend"], "pi")
        self.assertEqual(status["effective_chain"], ["orca", "pi"])
        self.assertEqual(status["model_source"], "pi_native")
        self.assertIsNone(status["degrade_reason"])
        self.assertFalse(status["layers"]["magpie"]["available"])
        self.assertTrue(status["layers"]["pi"]["ready"])

        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "pi")
        self.assertEqual(plan["_model_source"], "pi_native")
        self.assertEqual(plan["_effective_chain"], ["orca", "pi"])
        self.assertFalse((self.state / "pi-agent" / "models.json").exists())
        self.assertIsNotNone(record_path)
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertFalse(record["has_models"])
        trace = plan["_stack_trace"]
        self.assertEqual([entry["layer"] for entry in trace], ["orca", "pi", "magpie"])
        self.assertEqual(trace[2]["status"], "skipped")
        self.assertIn("native credentials", trace[2]["detail"])

    def test_missing_pi_degrades_stack_to_rules_with_reason(self) -> None:
        env = self.base_env(FREETV_PI_COMMAND="/nonexistent/pi")
        runtime = self.runtime(env)
        status = runtime.status()
        self.assertEqual(status["active_backend"], "rules")
        self.assertEqual(status["effective_chain"], ["rules"])
        self.assertIn("PI_UNAVAILABLE", status["degrade_reason"])
        self.assertIn("fallback to rules", status["degrade_reason"])
        self.assertEqual(status["degrade"]["layer"], "pi")

        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "rules")
        self.assertEqual(plan["_fallback"], "PI_UNAVAILABLE")
        self.assertEqual(plan["_effective_chain"], ["rules"])
        self.assertIn("PI_UNAVAILABLE", plan["_degrade_reason"])
        trace = plan["_stack_trace"]
        self.assertEqual([entry["layer"] for entry in trace], ["orca", "pi", "magpie", "rules"])
        self.assertEqual(trace[1]["status"], "degraded")
        self.assertEqual(trace[-1]["status"], "ok")
        self.assertIn("PI_UNAVAILABLE", trace[-1]["detail"])

        strict = self.runtime(env, fallback_to_scripted=False)
        with self.assertRaises(PlannerError) as caught:
            strict.plan("打开 Kodi", {})
        self.assertEqual(caught.exception.code, "PI_UNAVAILABLE")

    def test_missing_orca_cli_in_auto_mode_uses_direct_wrapper_for_pi_stack(self) -> None:
        env = self.base_env(
            FREETV_ORCA_WRAPPER_MODE="auto",
            FREETV_ORCA_CLI="/nonexistent/orca",
            FREETV_ORCA_COMMAND="/nonexistent/opencode",
        )
        runtime = self.runtime(env)
        status = runtime.status()
        self.assertEqual(status["wrapper_mode"], "direct")
        self.assertTrue(status["layers"]["orca"]["available"])
        self.assertEqual(status["active_backend"], "pi")
        self.assertEqual(status["effective_chain"], ["orca", "pi", "magpie"])

        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "pi")
        self.assertEqual(plan["_orca"]["wrapper_mode"], "direct")
        self.assertEqual(plan["_effective_chain"], ["orca", "pi", "magpie"])

    def test_pi_timeout_degrades_to_rules_and_preserves_reason(self) -> None:
        env = self.base_env(FAKE_PI_SLEEP="5")
        runtime = self.runtime(env, timeout_s=0.2)
        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "rules")
        self.assertEqual(plan["_fallback"], "TIMEOUT")
        self.assertEqual(plan["_effective_chain"], ["rules"])
        self.assertIn("TIMEOUT", plan["_degrade_reason"])
        self.assertIn("fallback to rules", plan["_degrade_reason"])
        trace = plan["_stack_trace"]
        self.assertEqual(trace[1]["layer"], "pi")
        self.assertEqual(trace[1]["status"], "degraded")
        self.assertIn("exceeded", trace[1]["detail"])
        self.assertIn("TIMEOUT", plan["_degrade_reason"])
        status = runtime.status()
        self.assertEqual(status["effective_chain"], ["rules"])
        self.assertIn("TIMEOUT", status["degrade_reason"])

    def test_malformed_pi_output_degrades_to_rules_with_reason(self) -> None:
        env = self.base_env(FAKE_PI_OUTPUT="malformed")
        runtime = self.runtime(env)
        plan = runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "rules")
        self.assertEqual(plan["_fallback"], "PLANNER_INVALID_RESPONSE")
        self.assertIn("PLANNER_INVALID_RESPONSE", plan["_degrade_reason"])
        self.assertEqual(plan["_effective_chain"], ["rules"])
        trace = plan["_stack_trace"]
        self.assertEqual(trace[1]["status"], "degraded")
        self.assertEqual(trace[-1]["layer"], "rules")

    def test_explicit_legacy_backends_still_resolve(self) -> None:
        env = self.base_env()
        rules_runtime = self.runtime(env, initial_backend="rules")
        rules_plan = rules_runtime.plan("打开 Kodi", {})
        self.assertEqual(rules_plan["_planner"], "rules")
        self.assertIsNone(rules_plan["_fallback"])
        self.assertIsNone(rules_plan["_degrade_reason"])

        magpie_runtime = self.runtime(env, initial_backend="magpie")
        status = magpie_runtime.status()
        self.assertEqual(status["active_backend"], "magpie")
        self.assertEqual(status["effective_chain"], ["magpie"])
        plan = magpie_runtime.plan("打开 Kodi", {})
        self.assertEqual(plan["_planner"], "magpie")
        self.assertEqual(plan["_model_source"], "magpie")


class StackWebApiTests(LinuxGatewayTestCase):
    def setUp(self) -> None:
        super().setUp()
        agent = AgentRuntime(
            self.state_dir, scripted=LinuxScriptedPlanner(),
            manifest=ToolManifest(LINUX_MANIFEST), backend="linux",
            env={"PATH": "/nonexistent", "HOME": str(self.state_dir / "home")},
            initial_backend="stack",
        )
        self.remote = WebRemote(self.gateway, self.state_dir / "audit.jsonl", agent=agent)
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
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

    def test_agent_status_exposes_stack_contract_and_command_trace(self) -> None:
        with mock.patch("freetv.agent_runtime._which", return_value=None):
            code, status = self.request("/api/agent/status")
            self.assertEqual(code, 200)
            self.assertEqual(status["architecture"], "stack")
            self.assertEqual(set(status["layers"]), {"magpie", "pi", "orca"})
            self.assertEqual(status["effective_chain"], ["rules"])
            self.assertIn("PI_UNAVAILABLE", status["degrade_reason"])
            self.assertEqual(set(status["backends"]), {"rules", "orca", "pi", "magpie"})
            self.assertEqual(status["configured_backend"], "stack")
            self.assertIsInstance(status["stack_trace"], list)

            code, switched = self.request("/api/agent/backend", {"backend": "stack"})
            self.assertEqual(code, 200)
            self.assertEqual(switched["configured_backend"], "stack")

            code, command = self.request("/api/command", {"text": "打开 Kodi", "session_id": "stack-web"})
            self.assertEqual(code, 200)
            self.assertTrue(command["ok"], command)
            planner = command["planner"]
            self.assertEqual(planner["requested"], "stack")
            self.assertEqual(planner["used"], "rules")
            self.assertEqual(planner["fallback_reason"], "PI_UNAVAILABLE")
            self.assertEqual(planner["effective_chain"], ["rules"])
            self.assertIn("PI_UNAVAILABLE", planner["degrade_reason"])
            self.assertEqual(planner["stack_trace"][-1]["layer"], "rules")

            code, error = self.request("/api/agent/backend", {"backend": "bogus"})
            self.assertEqual(code, 400)
            self.assertFalse(error["ok"])

    def test_page_exposes_stack_layers_and_controls(self) -> None:
        code, page = self.request("/")
        self.assertEqual(code, 200)
        combined = page + (ROOT / "freetv" / "static" / "console.js").read_text(encoding="utf-8")
        for marker in (
            "agentStack", "layerMagpie", "layerPi", "layerOrca", "agentChain",
            "组合栈 Stack", "Magpie 网关", "Pi 运行时", "Orca 包装层", "effective_chain",
        ):
            self.assertIn(marker, combined)


if __name__ == "__main__":
    unittest.main()
