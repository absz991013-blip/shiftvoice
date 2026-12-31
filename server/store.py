"""Tiny JSON-file store for approved log rows (demo only).

There is deliberately no worker/author column anywhere in the record shape.
The approval carries the session id so a row traces back to the dialogue that
produced it (the same rule as the ShiftVoice 1.x demo).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ALLOWED_RECORD_KEYS = {
    "id",
    "recorded_at",
    "lane",
    "session_id",
    "cmms_order",
    "logbook_row",
    "approved_by",
    "source",
    "engineer_note",
}


class Store:
    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.state_dir / "approved_logs.json"
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write(self, rows: list[dict]) -> None:
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
        tmp.replace(self.path)

    def list_rows(self) -> list[dict]:
        return self._read()

    def next_work_order(self) -> str:
        rows = self._read()
        highest = 88213
        for r in rows:
            rid = str(r.get("id", ""))
            digits = "".join(ch for ch in rid if ch.isdigit())
            if digits:
                highest = max(highest, int(digits))
        return f"WO-{highest + 1}"

    def add_approved(self, record: dict) -> dict:
        # Drop anything that is not part of the record schema (defence in depth).
        clean = {k: v for k, v in record.items() if k in ALLOWED_RECORD_KEYS}
        with self._lock:
            rows = self._read()
            if not clean.get("id"):
                clean["id"] = self.next_work_order()
            clean["recorded_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            rows.append(clean)
            self._write(rows)
        return clean
