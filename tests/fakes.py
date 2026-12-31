"""Shared test doubles (no network)."""
from __future__ import annotations

SAMPLE_VISION_PARSED = {
    "document_type": "handwritten_log",
    "handwriting_quality": "mixed",
    "notes": "",
    "station": {"value": "Station 51", "confidence": 0.94, "evidence": "Station 51"},
    "shift": {"value": "B", "confidence": 0.95, "evidence": "Shift: B"},
    "date": {"value": "2026-12-17", "confidence": 0.92, "evidence": "17-12-2026"},
    "asset_tag": {"value": "ST51-R2", "confidence": 0.96, "evidence": "Asset: ST51-R2"},
    "fault_code": {"value": "AL-412", "confidence": 0.97, "evidence": "Alarm: AL-412"},
    "symptom": {"value": "Arm does not hold at brake release", "confidence": 0.93, "evidence": "arm does not hold at brake release"},
    "measurement": {"value": "19.4 V at CN-04 pins 3-4", "confidence": 0.91, "evidence": "19.4 V"},
    "cause": {"value": "Brake relay contact resistance", "confidence": 0.9, "evidence": "relay contact resistance"},
    "action": {"value": "Replaced relay P/N 4-1120-A, re-test passed", "confidence": 0.94, "evidence": "replaced relay P/N 4-1120-A"},
    "part_number": {"value": "4-1120-A", "confidence": 0.95, "evidence": "4-1120-A"},
    "part_lot": {"value": "26K14", "confidence": 0.9, "evidence": "Lot: 26K14"},
    "downtime": {"value": "23 min", "confidence": 0.93, "evidence": "23 min"},
    "safety_flag": {"value": "no", "confidence": 0.9, "evidence": "no safety hold"},
}

SAMPLE_ANSWER_PARSED = {
    "answered": True,
    "answer": "Step 6 asks for 42 Nm because the bracket carries an e-coat layer. The 38 Nm value was deviation DE-118, expired 21 November 2026.",
    "citations": [1, 2],
    "confidence": 0.91,
    "needs_team_leader": False,
    "missing_document": "",
}

SAMPLE_DRAFT_PARSED = {
    "cmms_order": {
        "asset_tag": "ST51-R2",
        "fault_code": "AL-412",
        "symptom": "Arm does not hold at brake release",
        "measurement": "19.4 V at CN-04 pins 3-4",
        "cause": "Brake relay contact resistance",
        "action": "Replaced relay P/N 4-1120-A, re-test passed",
        "part_number": "4-1120-A",
        "part_lot": "26K14",
        "downtime_min": "23",
        "safety_class_unchanged": True,
        "worker": "Kim",  # must be stripped by validate_log_draft
    },
    "logbook_row": {
        "date": "17-12",
        "shift": "B",
        "asset": "ST51-R2",
        "code": "AL-412",
        "action": "Relay 4-1120-A",
        "min": "23",
    },
    "missing_fields": [],
    "needs_engineer_approval": False,
    "engineer_note": "",
}

SAMPLE_HANDOVER_PARSED = {
    "first_ten_minutes": [
        {"item_id": 2, "why": "AL-412 brake fault repeats [2].", "first_action": "Check relay lot before line start."},
        {"item_id": 99, "why": "ghost [99]", "first_action": "none"},
        {"item_id": 1, "why": "Torque item [1].", "first_action": "Verify step 6 torque."},
    ],
    "summary": "Two open items.",
    "citations": [2, 99],
}


class FakeClient:
    """Stands in for NebiusClient. Replies are queued per kind."""

    def __init__(self, replies=None):
        self.replies = replies or {}
        self.calls = []
        self.spend_usd = 0.0
        self.cap = 3.0

    def _next(self, kind, default):
        queue = self.replies.get(kind)
        if isinstance(queue, list) and queue:
            return queue.pop(0)
        if queue is not None and not isinstance(queue, list):
            return queue
        return default

    def structured(self, model, messages, schema, **kw):
        kind = kw.get("kind", "structured")
        self.calls.append({"type": "structured", "kind": kind, "model": model, "messages": messages, "schema_name": kw.get("schema_name")})
        parsed = self._next(kind, SAMPLE_ANSWER_PARSED if kind == "ask" else SAMPLE_DRAFT_PARSED)
        return {
            "parsed": parsed,
            "model": model,
            "usage": {"prompt_tokens": 2000, "completion_tokens": 120},
            "cost_usd": 0.0004,
            "latency_ms": 25,
            "format_used": "json_schema",
            "content": "",
        }

    def vision(self, model, **kw):
        self.calls.append({"type": "vision", "kind": "vision", "model": model, "schema_name": kw.get("schema_name"),
                           "system_prompt": kw.get("system_prompt"), "user_prompt": kw.get("user_prompt"),
                           "bytes": len(kw.get("image_bytes") or b"")})
        parsed = self._next("vision", SAMPLE_VISION_PARSED)
        return {
            "parsed": parsed,
            "model": model,
            "usage": {"prompt_tokens": 2600, "completion_tokens": 420},
            "cost_usd": 0.0012,
            "latency_ms": 180,
            "format_used": "json_schema",
            "content": "",
        }

    def budget_state(self):
        return {"spent_usd": self.spend_usd, "cap_usd": self.cap, "calls": len(self.calls)}
