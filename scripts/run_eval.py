"""Evaluation harness for ShiftVoice 2.0.

Replay mode needs no key and checks the guards end-to-end with fixtures.
Live mode calls Nebius Token Factory for real (uses $25 Token Factory credits).

    python scripts/run_eval.py --mode replay
    NEBIUS_API_KEY=... python scripts/run_eval.py --mode live

Results are saved to proof/eval-<mode>-<date>.json.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.config import Settings  # noqa: E402
from server.guard import lane_for_extraction, normalize_extraction  # noqa: E402
from server.pipeline import Service  # noqa: E402

BASE_EXTRACTION = {
    "document_type": "handwritten_log",
    "handwriting_quality": "clear",
    "notes": "",
    "station": {"value": "Station 51", "confidence": 0.95, "evidence": "Station 51"},
    "shift": {"value": "B", "confidence": 0.95, "evidence": "B"},
    "date": {"value": "2026-12-17", "confidence": 0.95, "evidence": "17-12-2026"},
    "asset_tag": {"value": "ST51-R2", "confidence": 0.97, "evidence": "ST51-R2"},
    "fault_code": {"value": "AL-412", "confidence": 0.97, "evidence": "AL-412"},
    "symptom": {"value": "Arm does not hold at brake release", "confidence": 0.94, "evidence": "arm does not hold"},
    "measurement": {"value": "19.4 V at CN-04 pins 3-4", "confidence": 0.92, "evidence": "19.4 V"},
    "cause": {"value": "Brake relay contact resistance", "confidence": 0.9, "evidence": "relay contact"},
    "action": {"value": "Replaced relay P/N 4-1120-A, re-test passed", "confidence": 0.93, "evidence": "replaced relay"},
    "part_number": {"value": "4-1120-A", "confidence": 0.95, "evidence": "4-1120-A"},
    "part_lot": {"value": "26K14", "confidence": 0.91, "evidence": "26K14"},
    "downtime": {"value": "23 min", "confidence": 0.93, "evidence": "23 min"},
    "safety_flag": {"value": "no", "confidence": 0.9, "evidence": "no safety hold"},
}


def gate_case_extraction(case: dict) -> dict:
    ex = copy.deepcopy(BASE_EXTRACTION)
    for k, v in (case.get("override") or {}).items():
        ex[k] = v
    for k, v in (case.get("meta") or {}).items():
        ex[k] = v
    return ex


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["replay", "live"], default="replay")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    os.environ["SHIFTVOICE_MODE"] = args.mode
    if args.mode == "live" and not os.environ.get("NEBIUS_API_KEY"):
        print("NEBIUS_API_KEY is required for --mode live")
        return 2
    settings = Settings()
    svc = Service(settings)
    if args.mode == "live" and not svc.live:
        print("live mode requested but the service is not live (missing key?)")
        return 2

    cases = json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))
    results = {"mode": args.mode, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "grounded": [], "gate": []}

    g_pass = 0
    for c in cases["grounded"]:
        r = svc.ask(c["question"])
        expect = c["expect"]
        ok = False
        detail = {}
        if expect == "schema_refusal":
            ok = r.get("abstain_reason") == "schema_refusal"
        elif expect == "abstain":
            ok = (not r.get("answered"))
        elif expect == "answer":
            cited = [x["id"] for x in (r.get("citations") or [])]
            top_hit = ((r.get("retrieval") or {}).get("hits") or [{}])[0].get("id")
            ok = bool(r.get("answered")) and (c["cite_doc"] in cited or c["cite_doc"] == top_hit)
            detail = {"cited": cited, "top_hit": top_hit}
        g_pass += int(ok)
        row = {
            "id": c["id"], "question": c["question"], "expect": expect, "pass": ok,
            "answered": r.get("answered"), "abstain_reason": r.get("abstain_reason"),
            "confidence": r.get("confidence"), "cited": [x["id"] for x in (r.get("citations") or [])],
            "cost_usd": r.get("cost_usd"), "latency_ms": r.get("latency_ms"), **detail,
        }
        results["grounded"].append(row)
        flag = "PASS" if ok else "FAIL"
        print(f"{flag} {c['id']} [{expect}] {c['question'][:64]!r} -> answered={r.get('answered')} reason={r.get('abstain_reason')} cited={row['cited']}")

    e_pass = 0
    for c in cases["gate_cases"]:
        norm = normalize_extraction(gate_case_extraction(c))
        gate = lane_for_extraction(norm, field_floor=settings.field_confidence_floor)
        ok = gate["lane"] == c["expect_lane"]
        e_pass += int(ok)
        results["gate"].append({"id": c["id"], "note": c["note"], "expect": c["expect_lane"], "got": gate["lane"], "pass": ok, "reasons": gate["reasons"]})
        print(f"{'PASS' if ok else 'FAIL'} {c['id']} expect={c['expect_lane']} got={gate['lane']} · {c['note']}")

    results["summary"] = {
        "grounded_pass": g_pass, "grounded_total": len(cases["grounded"]),
        "gate_pass": e_pass, "gate_total": len(cases["gate_cases"]),
        "total_cost_usd": round(svc.client.budget_state()["spent_usd"], 6) if svc.client else 0.0,
    }
    out = args.out or str(ROOT / "proof" / f"eval-{args.mode}-{time.strftime('%Y-%m-%d')}.json")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(results["summary"], ensure_ascii=False))
    print("saved:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
