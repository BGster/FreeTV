from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.transport import FakeDeviceTransport


REQUIRED_AUDIT_FIELDS = {
    "trace_id", "session_id", "actor", "tool", "version", "risk", "decision",
    "args_redacted", "result_status", "error_code", "latency_ms", "backend", "timestamp",
}


class GatewayTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-stage0-test-")
        self.state_dir = Path(self.temporary.name)
        self.transport = FakeDeviceTransport(self.state_dir)
        self.audit = AuditLog(self.state_dir / "audit.jsonl")
        self.gateway = ToolGateway(self.transport, self.state_dir, audit=self.audit)

    def tearDown(self) -> None:
        self.gateway.executor.shutdown(wait=True, cancel_futures=True)
        self.temporary.cleanup()

    def audit_records(self) -> list[dict]:
        path = self.state_dir / "audit.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
