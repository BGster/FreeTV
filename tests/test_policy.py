from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

from freetv.confirmations import CONFIRM_TTL_SECONDS, ConfirmationError, ConfirmationStore

from tests.helpers import GatewayTestCase


ROOT = Path(__file__).resolve().parents[1]


class RiskPolicyTests(GatewayTestCase):
    def test_low_volume_is_r1_high_volume_needs_approval_and_receipt_prevents_replay(self) -> None:
        low = self.gateway.call("device.set_volume", {"volume": 20})
        self.assertTrue(low["ok"], low)
        self.assertEqual(low["meta"]["risk"], "R1")
        self.assertEqual(self.transport.read_state()["volume"]["media"], 20)

        with mock.patch.object(self.transport, "set_volume", wraps=self.transport.set_volume) as wrapped:
            first = self.gateway.call("device.set_volume", {"volume": 95}, call_id="volume-95")
            self.assertFalse(first["ok"])
            self.assertEqual(first["error"]["code"], "CONFIRM_REQUIRED")
            self.assertEqual(self.transport.read_state()["volume"]["media"], 20)
            wrapped.assert_not_called()
            details = first["error"]["details"]
            self.assertEqual(details["summary"]["arguments"]["volume"], 95)

            approved = self.gateway.confirmations.decide(details["confirm_id"], True)
            self.assertEqual(approved["status"], "approved")
            retry = self.gateway.call("device.set_volume", {"volume": 95}, call_id="volume-95")
            self.assertTrue(retry["ok"], retry)
            self.assertEqual(retry["meta"]["risk"], "R2")
            self.assertEqual(self.transport.read_state()["volume"]["media"], 95)
            self.assertEqual(wrapped.call_count, 1)

            duplicate = self.gateway.call("device.set_volume", {"volume": 95}, call_id="volume-95")
            self.assertTrue(duplicate["ok"])
            self.assertTrue(duplicate["meta"]["deduplicated"])
            self.assertEqual(wrapped.call_count, 1)

    def test_r2_deny_has_no_side_effect(self) -> None:
        first = self.gateway.call("device.set_volume", {"volume": 96}, call_id="volume-denied")
        confirm_id = first["error"]["details"]["confirm_id"]
        denied = self.gateway.confirmations.decide(confirm_id, False)
        self.assertEqual(denied["status"], "denied")
        retry = self.gateway.call("device.set_volume", {"volume": 96}, call_id="volume-denied")
        self.assertFalse(retry["ok"])
        self.assertEqual(retry["error"]["code"], "CONFIRM_DENIED")
        self.assertEqual(self.transport.read_state()["volume"]["media"], 30)

    def test_r2_expires_after_exactly_30_seconds_and_cannot_be_approved(self) -> None:
        now = [1_800_000_000.0]
        self.gateway.confirmations = ConfirmationStore(self.state_dir / "confirmations.json", clock=lambda: now[0])
        first = self.gateway.call("device.set_volume", {"volume": 97}, call_id="volume-expired")
        details = first["error"]["details"]
        records = self.gateway.confirmations._records()
        record = records[details["confirm_id"]]
        self.assertEqual(record["expires_epoch"] - record["created_epoch"], CONFIRM_TTL_SECONDS)
        self.assertEqual(CONFIRM_TTL_SECONDS, 30)
        now[0] += 31
        with self.assertRaises(ConfirmationError) as caught:
            self.gateway.confirmations.decide(details["confirm_id"], True)
        self.assertEqual(caught.exception.code, "CONFIRM_EXPIRED")
        retry = self.gateway.call("device.set_volume", {"volume": 97}, call_id="volume-expired")
        self.assertEqual(retry["error"]["code"], "CONFIRM_EXPIRED")
        self.assertEqual(self.transport.read_state()["volume"]["media"], 30)

    def test_r3_r4_and_unregistered_tools_are_fail_closed(self) -> None:
        for tool, risk in [("app.install", "R3"), ("debug.shell", "R4"), ("system.root", "R4"), ("unknown.tool", "R3")]:
            with self.subTest(tool=tool):
                result = self.gateway.call(tool, {"command": "synthetic-not-executed"})
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "POLICY_BLOCKED")
                self.assertEqual(result["meta"]["risk"], risk)
        self.assertFalse((self.state_dir / "device.json").exists())
        blocks = [record for record in self.audit_records() if record["event"] == "policy.block"]
        self.assertEqual(len(blocks), 4)
        self.assertTrue(all(record["error_code"] == "POLICY_BLOCKED" for record in blocks))

    def test_terminal_confirm_works_across_independent_cli_processes(self) -> None:
        base = [sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir)]
        first = subprocess.run(
            base + ["call", "device.set_volume", "--args", '{"volume":95}', "--call-id", "cli-volume"],
            cwd=ROOT, text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(first.returncode, 1, first.stderr)
        pending = json.loads(first.stdout)
        confirm_id = pending["error"]["details"]["confirm_id"]
        self.assertEqual(self.transport.read_state()["volume"]["media"], 30)

        approved = subprocess.run(base + ["confirm", confirm_id, "--approve"], cwd=ROOT, text=True, capture_output=True, timeout=10, check=False)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        retry = subprocess.run(
            base + ["call", "device.set_volume", "--args", '{"volume":95}', "--call-id", "cli-volume"],
            cwd=ROOT, text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertTrue(json.loads(retry.stdout)["ok"])
        self.assertEqual(self.transport.read_state()["volume"]["media"], 95)
