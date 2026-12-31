"""Live smoke probe for Nebius Token Factory (run after the API key is set).

    NEBIUS_API_KEY=... python scripts/live_probe.py

Checks, in order:
  1. GET /models — configured model IDs are present in the catalog
  2. text model   — tiny structured JSON call (Qwen3-30B-A3B-Instruct-2507)
  3. vision model — the bundled synthetic log photo (nvidia/Nemotron-3.5-Super-VL)
  4. draft model  — tiny structured JSON call (nvidia/Nemotron-3_5-Lightning)

The API key is never printed or written. Results land in proof/live-probe-<date>.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.config import Settings  # noqa: E402
from server.nebius_client import NebiusClient  # noqa: E402

TINY_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "echo": {"type": "string"}},
    "required": ["ok", "echo"],
    "additionalProperties": False,
}


def main() -> int:
    os.environ["SHIFTVOICE_MODE"] = "live"
    s = Settings()
    if not s.api_key:
        print("NEBIUS_API_KEY is not set")
        return 2
    client = NebiusClient(
        api_key=s.api_key,
        base_url=s.base_url,
        timeout=s.request_timeout,
        max_retries=s.max_retries,
        budget_cap_usd=s.budget_cap_usd,
        usage_path=str(s.state_dir / "usage.json"),
    )
    report: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "base_url": s.base_url, "checks": []}

    models = client.list_models()
    ids = sorted(m.get("id") for m in (models.get("data") or []) if isinstance(m, dict) and m.get("id"))
    wanted = {"vision": s.vision_model, "text": s.text_model, "draft": s.draft_model}
    present = {role: (mid in ids) for role, mid in wanted.items()}
    report["catalog_count"] = len(ids)
    report["models_present"] = present
    report["checks"].append({"name": "list_models", "status": 200, "count": len(ids), "present": present})
    print(f"models in catalog: {len(ids)} · present: {present}")
    if not all(present.values()):
        report["missing_models"] = [mid for role, mid in wanted.items() if not present[role]]

    text_out = client.structured(
        s.text_model,
        [
            {"role": "system", "content": "Reply with a JSON object that matches the schema exactly."},
            {"role": "user", "content": "Return ok=true and echo the word shiftvoice."},
        ],
        TINY_SCHEMA,
        schema_name="probe",
        max_tokens=300,
        kind="probe_text",
    )
    report["checks"].append({
        "name": "text_structured",
        "model": text_out["model"],
        "format_used": text_out.get("format_used"),
        "parsed": text_out["parsed"],
        "usage": text_out["usage"],
        "cost_usd": text_out["cost_usd"],
        "latency_ms": text_out["latency_ms"],
    })
    print("text structured:", text_out["parsed"], "format:", text_out.get("format_used"), "cost $", text_out["cost_usd"])

    photo = ROOT / "fixtures" / "sample_log_shift_b.jpg"
    if photo.exists():
        img = photo.read_bytes()
        vision_out = client.vision(
            s.vision_model,
            system_prompt=(
                "You are a vision reader. Reply with JSON only. "
                "Return ok=true and echo what document_type this photo shows "
                "(handwritten_log, hmi_alarm_screen, nameplate, part_label or other)."
            ),
            user_prompt="Read the attached plant record photo.",
            schema={"type": "object", "properties": {"ok": {"type": "boolean"}, "echo": {"type": "string"}},
                    "required": ["ok", "echo"], "additionalProperties": False},
            schema_name="probe_vision",
            image_bytes=img,
            mime="image/jpeg",
            max_tokens=s.max_output_tokens,
        )
        report["checks"].append({
            "name": "vision_structured",
            "model": vision_out["model"],
            "format_used": vision_out.get("format_used"),
            "parsed": vision_out["parsed"],
            "usage": vision_out["usage"],
            "cost_usd": vision_out["cost_usd"],
            "latency_ms": vision_out["latency_ms"],
        })
        print("vision structured:", vision_out["parsed"], "cost $", vision_out["cost_usd"], "latency", vision_out["latency_ms"], "ms")

    draft_out = client.structured(
        s.draft_model,
        [
            {"role": "system", "content": "Reply with a JSON object that matches the schema exactly."},
            {"role": "user", "content": "Return ok=true and echo the word draft."},
        ],
        TINY_SCHEMA,
        schema_name="probe_draft",
        max_tokens=s.max_output_tokens,
        kind="probe_draft",
    )
    report["checks"].append({
        "name": "draft_structured",
        "model": draft_out["model"],
        "format_used": draft_out.get("format_used"),
        "parsed": draft_out["parsed"],
        "usage": draft_out["usage"],
        "cost_usd": draft_out["cost_usd"],
        "latency_ms": draft_out["latency_ms"],
    })
    print("draft structured:", draft_out["parsed"], "cost $", draft_out["cost_usd"])

    report["budget"] = client.budget_state()
    out = ROOT / "proof" / f"live-probe-{time.strftime('%Y-%m-%d')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved:", out)
    print("spent this session: $", report["budget"]["spent_usd"], "of cap $", report["budget"]["cap_usd"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
