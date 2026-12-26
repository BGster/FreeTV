from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install-agent-runtimes.sh"

FAKE_NODE_TEMPLATE = """#!/bin/sh
case "$1" in
  --version|-v) echo "{version}" ;;
  -p) echo "{major_minor}" ;;
  *) echo "{version}" ;;
esac
"""


def _write_fake_node(directory: Path, version: str, major_minor: str) -> None:
    path = directory / "node"
    path.write_text(
        FAKE_NODE_TEMPLATE.format(version=version, major_minor=major_minor), encoding="utf-8"
    )
    path.chmod(0o755)


class InstallAgentRuntimesScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.base_env = {
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
            "HOME": str(self.root),
            "PYTHONPATH": str(ROOT),
            "FREETV_REPO": str(ROOT),
            "LANG": "C.UTF-8",
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        environment = {**self.base_env, **env}
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=ROOT, env=environment, text=True, capture_output=True, timeout=30, check=False,
        )

    def test_script_syntax_and_executable_bit(self) -> None:
        syntax = subprocess.run(
            ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, timeout=10, check=False
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_check_probes_layers_and_agent_stack(self) -> None:
        _write_fake_node(self.bin_dir, "v22.19.0", "22 19")
        result = self.run_script("--check", "--state-dir", str(self.state))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        for marker in ("layer:magpie", "layer:pi", "layer:orca", "agent_stack"):
            self.assertIn(marker, output)
        self.assertFalse((self.state / "pi-agent" / "models.json").exists())

    def test_install_dry_run_plans_prebuilt_magpie_node_and_pi_configs(self) -> None:
        _write_fake_node(self.bin_dir, "v22.19.0", "22 19")
        result = self.run_script("--install", "--dry-run", "--state-dir", str(self.state))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("would download prebuilt Magpie binary", output)
        self.assertIn("magpie-linux-", output)
        self.assertIn("SHA256SUMS", output)
        self.assertIn("would run: npm install -g @earendil-works/pi-coding-agent", output)
        self.assertIn("would write Pi + Magpie example config", output)
        self.assertIn("models.json", output)
        self.assertIn("mcp.json", output)
        self.assertFalse((self.state / "pi-agent" / "models.json").exists())

    def test_install_dry_run_custom_magpie_url(self) -> None:
        _write_fake_node(self.bin_dir, "v22.19.0", "22 19")
        result = self.run_script(
            "--install", "--dry-run", "--state-dir", str(self.state),
            "--magpie-url", "https://example.test/releases/v1",
            FREETV_INSTALL_PI="0",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("https://example.test/releases/v1/magpie-linux-", output)
        self.assertIn("https://example.test/releases/v1/SHA256SUMS", output)
        self.assertNotIn("would run: npm install", output)

    def test_old_node_reports_nodesource_and_prebuilt_tarball_guidance(self) -> None:
        _write_fake_node(self.bin_dir, "v20.11.0", "20 11")
        result = self.run_script("--install", "--dry-run", "--state-dir", str(self.state))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("https://deb.nodesource.com/setup_22.x", output)
        self.assertIn("node-v22.19.0-linux-", output)
        self.assertIn("npm install -g @earendil-works/pi-coding-agent", output)
        self.assertNotIn("would run: npm install", output)

    def test_install_generates_placeholder_models_and_mcp_config(self) -> None:
        _write_fake_node(self.bin_dir, "v22.19.0", "22 19")
        result = self.run_script(
            "--install", "--state-dir", str(self.state),
            FREETV_INSTALL_PI="0", FREETV_INSTALL_MAGPIE="0",
            FREETV_MAGPIE_MODEL="demo-model", FREETV_MAGPIE_GATEWAY="http://127.0.0.1:3425/v1",
            MAGPIE_GATEWAY_KEY="dummy-secret-should-not-leak",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        models_path = self.state / "pi-agent" / "models.json"
        mcp_path = self.state / "pi-agent" / "mcp.json"
        self.assertTrue(models_path.is_file())
        self.assertTrue(mcp_path.is_file())
        models = json.loads(models_path.read_text(encoding="utf-8"))
        provider = models["providers"]["magpie"]
        self.assertEqual(provider["baseUrl"], "http://127.0.0.1:3425/v1")
        self.assertEqual(provider["api"], "openai-completions")
        self.assertEqual(provider["apiKey"], "${MAGPIE_GATEWAY_KEY}")
        self.assertEqual(provider["models"][0]["id"], "demo-model")
        mcp = json.loads(mcp_path.read_text(encoding="utf-8"))
        server = mcp["mcpServers"]["freetv"]
        self.assertEqual(server["command"], "python3")
        self.assertIn("mcp", server["args"])
        self.assertIn("--read-only", server["args"])
        combined = models_path.read_text(encoding="utf-8") + mcp_path.read_text(encoding="utf-8")
        self.assertNotIn("dummy-secret-should-not-leak", combined)


if __name__ == "__main__":
    unittest.main()
