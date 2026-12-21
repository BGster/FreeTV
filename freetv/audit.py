"""Append-only JSONL audit records with recursive secret/media redaction."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .util import utc_iso


_REQUIRED_FIELDS = (
    "trace_id", "session_id", "actor", "tool", "version", "risk", "decision",
    "args_redacted", "result_status", "error_code", "latency_ms", "backend", "timestamp",
)
_SENSITIVE_PARTS = ("token", "password", "passwd", "secret", "authorization", "cookie", "credential", "api_key", "apikey")
_MEDIA_PARTS = ("screenshot", "audio_base64", "image_base64")


def redact(value: Any, key: str = "") -> Any:
    normalized = key.lower().replace("-", "_")
    if any(part in normalized for part in _SENSITIVE_PARTS + _MEDIA_PARTS):
        return "<redacted>"
    if isinstance(value, dict):
        return {str(item_key): redact(item, str(item_key)) for item_key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, key) for item in value]
    if isinstance(value, str) and normalized in {"uri", "url"}:
        parts = urlsplit(value)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return value


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, event: str, **fields: Any) -> dict[str, Any]:
        record: dict[str, Any] = {
            "trace_id": None, "session_id": None, "actor": None, "tool": None,
            "version": None, "risk": None, "decision": "record", "args_redacted": {},
            "result_status": "ok", "error_code": None, "latency_ms": 0,
            "backend": None, "timestamp": utc_iso(),
        }
        record.update(fields)
        record["event"] = event
        record["args_redacted"] = redact(record.get("args_redacted", {}))
        for field in _REQUIRED_FIELDS:
            record.setdefault(field, None)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        return record
