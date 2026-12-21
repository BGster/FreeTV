"""Durable R2 terminal confirmations with 30 second expiry and one-time use."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from .util import new_id, read_json, utc_iso, write_json_atomic


CONFIRM_TTL_SECONDS = 30


class ConfirmationError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def arguments_hash(tool: str, arguments: dict[str, Any]) -> str:
    canonical = json.dumps({"tool": tool, "arguments": arguments}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ConfirmationStore:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock

    def _records(self) -> dict[str, Any]:
        return read_json(self.path, {})

    def _save(self, records: dict[str, Any]) -> None:
        write_json_atomic(self.path, records)

    def require(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        digest = arguments_hash(tool, arguments)
        records = self._records()
        for record in records.values():
            if record["args_hash"] == digest and record["status"] == "pending":
                if record["expires_epoch"] <= now:
                    record["status"] = "expired"
                    self._save(records)
                    raise ConfirmationError("CONFIRM_EXPIRED", "confirmation expired before approval")
                return record
        record = {
            "confirm_id": new_id("confirm"), "tool": tool, "args_hash": digest,
            "arguments": arguments, "created_at": utc_iso(now), "expires_at": utc_iso(now + CONFIRM_TTL_SECONDS),
            "created_epoch": now, "expires_epoch": now + CONFIRM_TTL_SECONDS, "status": "pending",
        }
        records[record["confirm_id"]] = record
        self._save(records)
        return record

    def decide(self, confirm_id: str, approve: bool) -> dict[str, Any]:
        records = self._records()
        record = records.get(confirm_id)
        if record is None:
            raise ConfirmationError("NOT_FOUND", "unknown confirm_id")
        if record["expires_epoch"] <= self.clock() and record["status"] == "pending":
            record["status"] = "expired"
            self._save(records)
            raise ConfirmationError("CONFIRM_EXPIRED", "confirmation expired; no action was executed")
        if record["status"] != "pending":
            raise ConfirmationError("CONFIRM_DENIED", f"confirmation is already {record['status']}")
        record["status"] = "approved" if approve else "denied"
        record["decided_at"] = utc_iso(self.clock())
        self._save(records)
        return record

    def consume(self, tool: str, arguments: dict[str, Any]) -> str:
        digest = arguments_hash(tool, arguments)
        records = self._records()
        candidates = [record for record in records.values() if record["args_hash"] == digest and record["tool"] == tool]
        if not candidates:
            raise ConfirmationError("CONFIRM_REQUIRED", "no matching confirmation")
        record = max(candidates, key=lambda item: item["created_epoch"])
        if record["expires_epoch"] <= self.clock():
            if record["status"] in {"pending", "approved"}:
                record["status"] = "expired"
                self._save(records)
            raise ConfirmationError("CONFIRM_EXPIRED", "confirmation expired; no action was executed")
        if record["status"] != "approved":
            raise ConfirmationError("CONFIRM_DENIED", f"confirmation is {record['status']}")
        record["status"] = "consumed"
        record["consumed_at"] = utc_iso(self.clock())
        self._save(records)
        return record["confirm_id"]
