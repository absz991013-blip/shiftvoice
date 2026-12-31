"""JSON schemas sent to Nebius Token Factory models.

Strict: every property is required and additionalProperties is false, so the
model cannot smuggle in a 'worker' field or other free-form keys. Server-side
validators (guard.py) still re-check every value after the call.
"""
from __future__ import annotations


def _field() -> dict:
    """One extracted field: value + calibrated confidence + verbatim evidence."""
    return {
        "type": "object",
        "properties": {
            "value": {"type": ["string", "null"]},
            "confidence": {"type": "number"},
            "evidence": {"type": "string"},
        },
        "required": ["value", "confidence", "evidence"],
        "additionalProperties": False,
    }


def _enum(values: list[str]) -> dict:
    return {"type": "string", "enum": values}


GROUNDED_ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answered": {"type": "boolean"},
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "integer"}},
        "confidence": {"type": "number"},
        "needs_team_leader": {"type": "boolean"},
        "missing_document": {"type": "string"},
    },
    "required": ["answered", "answer", "citations", "confidence", "needs_team_leader", "missing_document"],
    "additionalProperties": False,
}

_EXTRACTION_FIELDS = [
    "station",
    "shift",
    "date",
    "asset_tag",
    "fault_code",
    "symptom",
    "measurement",
    "cause",
    "action",
    "part_number",
    "part_lot",
    "downtime",
    "safety_flag",
]

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "document_type": _enum(["handwritten_log", "hmi_alarm_screen", "nameplate", "part_label", "other"]),
        "handwriting_quality": _enum(["clear", "mixed", "poor"]),
        "notes": {"type": "string"},
        **{name: _field() for name in _EXTRACTION_FIELDS},
    },
    "required": ["document_type", "handwriting_quality", "notes", *_EXTRACTION_FIELDS],
    "additionalProperties": False,
}

LOG_DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "cmms_order": {
            "type": "object",
            "properties": {
                "asset_tag": {"type": "string"},
                "fault_code": {"type": "string"},
                "symptom": {"type": "string"},
                "measurement": {"type": "string"},
                "cause": {"type": "string"},
                "action": {"type": "string"},
                "part_number": {"type": "string"},
                "part_lot": {"type": "string"},
                "downtime_min": {"type": "string"},
                "safety_class_unchanged": {"type": "boolean"},
            },
            "required": [
                "asset_tag",
                "fault_code",
                "symptom",
                "measurement",
                "cause",
                "action",
                "part_number",
                "part_lot",
                "downtime_min",
                "safety_class_unchanged",
            ],
            "additionalProperties": False,
        },
        "logbook_row": {
            "type": "object",
            "properties": {
                "date": {"type": "string"},
                "shift": {"type": "string"},
                "asset": {"type": "string"},
                "code": {"type": "string"},
                "action": {"type": "string"},
                "min": {"type": "string"},
            },
            "required": ["date", "shift", "asset", "code", "action", "min"],
            "additionalProperties": False,
        },
        "missing_fields": {"type": "array", "items": {"type": "string"}},
        "needs_engineer_approval": {"type": "boolean"},
        "engineer_note": {"type": "string"},
    },
    "required": ["cmms_order", "logbook_row", "missing_fields", "needs_engineer_approval", "engineer_note"],
    "additionalProperties": False,
}

HANDOVER_BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "first_ten_minutes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer"},
                    "why": {"type": "string"},
                    "first_action": {"type": "string"},
                },
                "required": ["item_id", "why", "first_action"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["first_ten_minutes", "summary", "citations"],
    "additionalProperties": False,
}

EXTRACTION_FIELD_NAMES = _EXTRACTION_FIELDS
