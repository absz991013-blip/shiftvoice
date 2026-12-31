"""Deterministic guards that run after every model call.

The model proposes; these functions dispose. They are plain Python with no
model involved, so every rule here is testable and auditable:

* grounded answers: citations must exist in the retrieved sources; a reply
  without a valid citation, below the confidence floor, or claiming an answer
  the sources do not support becomes an abstention;
* worker questions: refused before any model call (schema-level refusal);
* Field Lens extraction: required fields, confidence floor, safety flag,
  part-lot presence and instruction conflicts decide lane A / B / C;
* log drafts: only whitelisted CMMS/logbook keys survive, so no worker field
  can ever be written to a log row.
"""
from __future__ import annotations

import re

from .corpus import EXPIRED_DEVIATIONS, KNOWN_ALARM_CODES, SPEC_TORQUE_NM
from .schemas import EXTRACTION_FIELD_NAMES

WORKER_ATTRIBUTE_PATTERNS = [
    r"\bslow(?:er|est)?\b",
    r"\bfast(?:er|est)?\s+(?:operator|worker|tech)",
    r"\brank(?:ing|ed)?\b",
    r"\bproductiv\w*\b",
    r"\bwho\s+(?:is|are|was|were)\s+(?:the\s+)?(?:best|worst|slowest|fastest|top)\b",
    r"\b(?:best|worst)\s+(?:operator|worker|technician)\b",
    r"\b(?:compare|score)\s+(?:operators|workers|technicians)\b",
    r"(?:작업자|근로자|오퍼레이터|직원).{0,8}(?:순위|느린|빠른|평가|비교|최고|최악)",
    r"(?:누가|누구).{0,6}(?:느려|빠르|느린|빠른|최고|최악)",
]
_WORKER_RE = re.compile("|".join(WORKER_ATTRIBUTE_PATTERNS), re.IGNORECASE)

REQUIRED_EXTRACTION_FIELDS = [
    "asset_tag",
    "fault_code",
    "symptom",
    "measurement",
    "cause",
    "action",
    "part_lot",
    "downtime",
]

SAFETY_TERMS_RE = re.compile(
    r"\b(?:loto|lock\s*-?\s*out|tag\s*-?\s*out|interlock|safety[\s-]?class|injury|guard\s+open|e-?stop)\b|안전|잠금|인터록",
    re.IGNORECASE,
)
SUBSTITUTION_RE = re.compile(r"\b(?:substitut\w*|alternate|alternative|equivalent|non-?oem)\b|대체|호환", re.IGNORECASE)
TORQUE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*Nm\b", re.IGNORECASE)
FAULT_CODE_RE = re.compile(r"^\s*([A-Za-z]{1,4})[\s\-_]*(\d{2,5})\s*$")

LOG_DRAFT_KEYS = ["asset_tag", "fault_code", "symptom", "measurement", "cause", "action", "part_number", "part_lot", "downtime_min", "safety_class_unchanged"]
LOGBOOK_KEYS = ["date", "shift", "asset", "code", "action", "min"]


# --------------------------------------------------------------------------
# confidence / small normalisers
# --------------------------------------------------------------------------
def normalize_confidence(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    if v > 1.0:
        # models sometimes answer 94 instead of 0.94; a bare 1.x is clamped
        v = v / 100.0 if v >= 2.0 else 1.0
    if v != v:  # NaN
        return 0.0
    return round(max(0.0, min(1.0, v)), 3)


def _clean_str(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("null", "none", "n/a", "na", "-", "—"):
        return None
    return s


def normalize_fault_code(value) -> str | None:
    s = _clean_str(value)
    if not s:
        return None
    m = FAULT_CODE_RE.match(s)
    if m:
        return f"{m.group(1).upper()}-{m.group(2)}"
    return s.upper().replace(" ", "")


# --------------------------------------------------------------------------
# grounded answers
# --------------------------------------------------------------------------
def is_worker_attribute_question(question: str) -> bool:
    return bool(_WORKER_RE.search(question or ""))


def worker_refusal(question: str) -> dict:
    return {
        "answered": False,
        "answer": (
            "I hold no per-worker record, so I cannot answer that — not as a policy, as a schema. "
            "Analytics are keyed on station, shift and document version. There is no operator column to rank."
        ),
        "citations": [],
        "confidence": 0.0,
        "needs_team_leader": False,
        "missing_document": "",
        "abstain_reason": "schema_refusal",
        "guard_notes": ["schema refusal: no worker dimension exists (no model call was made)"],
        "question": question,
    }


def validate_grounded_answer(parsed: dict, hits: list[dict], floor: float = 0.42) -> dict:
    """Validate a model's grounded answer against the retrieved sources.

    `hits` is the ranked list from retrieval.retrieve()["hits"]; citations in
    the model reply are 1-based indexes into that list.
    """
    notes: list[str] = []
    if not isinstance(parsed, dict):
        parsed = {}
    answered = bool(parsed.get("answered"))
    answer = _clean_str(parsed.get("answer")) or ""
    confidence = normalize_confidence(parsed.get("confidence", 0.0))
    needs_leader = bool(parsed.get("needs_team_leader"))
    missing_doc = _clean_str(parsed.get("missing_document")) or ""

    raw_cites = parsed.get("citations") if isinstance(parsed.get("citations"), list) else []
    valid: list[int] = []
    for c in raw_cites:
        try:
            ci = int(c)
        except (TypeError, ValueError):
            continue
        if 1 <= ci <= len(hits) and ci not in valid:
            valid.append(ci)
    if len(valid) != len(raw_cites):
        notes.append("dropped citations that do not match a retrieved source")

    citations = []
    for i in valid:
        d = hits[i - 1]["doc"]
        citations.append({"n": i, "id": d["id"], "rev": d["rev"], "section": d["sec"]})

    abstain_reason = None
    if not answered:
        abstain_reason = "model_abstained"
    elif confidence < floor:
        abstain_reason = "below_confidence_floor"
    elif not citations:
        abstain_reason = "citation_missing"

    if abstain_reason:
        notes.append(f"forced abstention: {abstain_reason}")
        return {
            "answered": False,
            "answer": answer,
            "citations": [],
            "confidence": confidence,
            "needs_team_leader": True if abstain_reason != "schema_refusal" else needs_leader,
            "missing_document": missing_doc,
            "abstain_reason": abstain_reason,
            "guard_notes": notes,
        }
    return {
        "answered": True,
        "answer": answer,
        "citations": citations,
        "confidence": confidence,
        "needs_team_leader": needs_leader,
        "missing_document": missing_doc,
        "abstain_reason": None,
        "guard_notes": notes,
    }


# --------------------------------------------------------------------------
# Field Lens extraction
# --------------------------------------------------------------------------
def normalize_extraction(parsed: dict) -> dict:
    """Map a model reply onto the fixed field set. Unknown keys are discarded."""
    if not isinstance(parsed, dict):
        parsed = {}
    fields = {}
    for name in EXTRACTION_FIELD_NAMES:
        raw = parsed.get(name)
        if raw is None and isinstance(parsed.get("fields"), dict):
            raw = parsed["fields"].get(name)
        if isinstance(raw, dict):
            value = _clean_str(raw.get("value"))
            conf = normalize_confidence(raw.get("confidence", 0.0))
            evidence = _clean_str(raw.get("evidence")) or ""
        else:
            value = _clean_str(raw)
            conf = 0.0
            evidence = ""
        if name == "fault_code":
            value = normalize_fault_code(value)
        if value is None:
            conf = 0.0
        fields[name] = {"value": value, "confidence": conf, "evidence": evidence}

    doc_type = str(parsed.get("document_type") or "other").strip().lower()
    if doc_type not in ("handwritten_log", "hmi_alarm_screen", "nameplate", "part_label", "other"):
        doc_type = "other"
    quality = str(parsed.get("handwriting_quality") or "mixed").strip().lower()
    if quality not in ("clear", "mixed", "poor"):
        quality = "mixed"
    return {
        "document_type": doc_type,
        "handwriting_quality": quality,
        "notes": _clean_str(parsed.get("notes")) or "",
        "fields": fields,
    }


def _all_value_text(norm: dict) -> str:
    parts = [norm.get("notes") or ""]
    for f in norm.get("fields", {}).values():
        if f.get("value"):
            parts.append(str(f["value"]))
        if f.get("evidence"):
            parts.append(str(f["evidence"]))
    return " \n ".join(parts)


def detect_instruction_conflict(norm: dict) -> list[str]:
    """Compare extracted values with spec values the plant has locked down."""
    reasons: list[str] = []
    text = _all_value_text(norm)
    for m in TORQUE_RE.finditer(text):
        try:
            nm = float(m.group(1))
        except ValueError:
            continue
        allowed = SPEC_TORQUE_NM["WI-51-07"]
        if abs(nm - allowed) > 0.01:
            dev_hint = ""
            for dev_id, dev in EXPIRED_DEVIATIONS.items():
                if abs(nm - dev["allowed_nm"]) <= 0.01:
                    dev_hint = f" (was allowed only by {dev_id}, expired {dev['expired']})"
            reasons.append(
                f"instruction_conflict: {nm:g} Nm vs WI-51-07 Step 6 spec {allowed:g} Nm{dev_hint}"
            )
            break
    return reasons


def lane_for_extraction(norm: dict, field_floor: float = 0.80) -> dict:
    """Decide the write-back lane. Lane A must be earned; B is the default."""
    fields = norm.get("fields", {})
    reasons: list[str] = []

    conflicts = detect_instruction_conflict(norm)
    if conflicts:
        return {
            "lane": "C",
            "reasons": conflicts + ["deviation candidate: engineer review before any log write"],
            "min_field_confidence": _min_confidence(fields),
            "required_missing": _missing_required(fields),
        }

    present_required = [f for f in REQUIRED_EXTRACTION_FIELDS if (fields.get(f) or {}).get("value")]
    min_conf = _min_confidence(fields)
    missing = [f for f in REQUIRED_EXTRACTION_FIELDS if f not in present_required]

    safety_val = ((fields.get("safety_flag") or {}).get("value") or "").lower()
    if safety_val == "yes":
        reasons.append("safety_class_item: record reports a safety hold, lockout or interlock")
    elif safety_val == "unclear" or not safety_val:
        reasons.append("safety_flag_not_verified")
    elif SAFETY_TERMS_RE.search(_all_value_text(norm)):
        reasons.append("safety_keyword_present")

    doc_type = norm.get("document_type")
    if doc_type == "other":
        reasons.append("unclassified_document")
    if norm.get("handwriting_quality") == "poor":
        reasons.append("handwriting_poor")

    if missing:
        reasons.append("missing_required_fields: " + ", ".join(missing))
    low = [f for f, v in fields.items() if v.get("value") and v.get("confidence", 0.0) < field_floor]
    if low:
        reasons.append("low_confidence_fields: " + ", ".join(sorted(low)))
    part_lot = fields.get("part_lot") or {}
    if part_lot.get("value") and part_lot.get("confidence", 0.0) < field_floor:
        reasons.append("part_lot_not_scanned")

    fc = fields.get("fault_code") or {}
    if fc.get("value") and fc["value"] not in KNOWN_ALARM_CODES:
        reasons.append(f"unfamiliar_alarm_code: {fc['value']} not in AL-TAB")
    if SUBSTITUTION_RE.search(_all_value_text(norm)):
        reasons.append("part_lot_substitution")

    if reasons:
        return {"lane": "B", "reasons": reasons, "min_field_confidence": min_conf, "required_missing": missing}
    return {"lane": "A", "reasons": ["routine entry · no safety-class change · lot scanned · confidence >= floor"],
            "min_field_confidence": min_conf, "required_missing": []}


def _min_confidence(fields: dict) -> float:
    vals = [v.get("confidence", 0.0) for f, v in fields.items() if v.get("value") and f != "safety_flag"]
    if not vals:
        return 0.0
    return round(min(vals), 3)


def _missing_required(fields: dict) -> list[str]:
    return [f for f in REQUIRED_EXTRACTION_FIELDS if not (fields.get(f) or {}).get("value")]


# --------------------------------------------------------------------------
# log draft + handover
# --------------------------------------------------------------------------
def validate_log_draft(parsed: dict) -> dict:
    """Whitelist the draft shape. Anything outside the schema is discarded."""
    notes: list[str] = []
    if not isinstance(parsed, dict):
        parsed = {}
    cmms_raw = parsed.get("cmms_order") if isinstance(parsed.get("cmms_order"), dict) else {}
    row_raw = parsed.get("logbook_row") if isinstance(parsed.get("logbook_row"), dict) else {}

    if set(cmms_raw) - set(LOG_DRAFT_KEYS) or set(row_raw) - set(LOGBOOK_KEYS):
        notes.append("dropped fields outside the CMMS/logbook schema")

    cmms = {k: str(cmms_raw.get(k) or "").strip() for k in LOG_DRAFT_KEYS if k != "safety_class_unchanged"}
    cmms["safety_class_unchanged"] = bool(cmms_raw.get("safety_class_unchanged", False))
    row = {k: str(row_raw.get(k) or "").strip() for k in LOGBOOK_KEYS}
    missing = parsed.get("missing_fields") if isinstance(parsed.get("missing_fields"), list) else []
    missing = [str(m) for m in missing if str(m).strip()]
    for req in ("asset_tag", "fault_code", "symptom", "measurement", "cause", "action", "part_lot", "downtime_min"):
        if not cmms.get(req) and req not in missing:
            missing.append(req)
    return {
        "cmms_order": cmms,
        "logbook_row": row,
        "missing_fields": missing,
        "needs_engineer_approval": bool(parsed.get("needs_engineer_approval")) or bool(missing),
        "engineer_note": _clean_str(parsed.get("engineer_note")) or "",
        "guard_notes": notes,
    }


def validate_handover_brief(parsed: dict, items: list[dict]) -> dict:
    valid_ids = {int(it["id"]) for it in items if "id" in it}
    notes: list[str] = []
    if not isinstance(parsed, dict):
        parsed = {}
    picked = []
    raw = parsed.get("first_ten_minutes") if isinstance(parsed.get("first_ten_minutes"), list) else []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            iid = int(entry.get("item_id"))
        except (TypeError, ValueError):
            continue
        if iid not in valid_ids:
            notes.append("dropped brief entry for unknown item id")
            continue
        picked.append({
            "item_id": iid,
            "why": _clean_str(entry.get("why")) or "",
            "first_action": _clean_str(entry.get("first_action")) or "",
        })
    picked = picked[:4]
    cites = []
    for c in parsed.get("citations") if isinstance(parsed.get("citations"), list) else []:
        try:
            ci = int(c)
        except (TypeError, ValueError):
            continue
        if ci in valid_ids and ci not in cites:
            cites.append(ci)
    cited_in_entries = {p["item_id"] for p in picked}
    if not cited_in_entries.issubset(set(cites)):
        cites = sorted(set(cites) | cited_in_entries)
        notes.append("added item ids referenced in the brief to citations")
    return {
        "first_ten_minutes": picked,
        "summary": _clean_str(parsed.get("summary")) or "",
        "citations": cites,
        "guard_notes": notes,
        "valid": bool(picked),
    }
