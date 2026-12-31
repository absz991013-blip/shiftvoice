"""Record a static replay transcript for the GitHub Pages demo (docs/demo/).

The Pages demo runs the same console (web/) without a server. A tiny shim
(docs/demo/replay-shim.js) intercepts /api/* and answers from the JSON this
script records — from the *replay-mode* Flask service, so every response is
already labelled mode="replay" / "no API call".

    python scripts/record_replay_transcript.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Replay mode with an isolated state dir so nothing is written to the repo.
os.environ["SHIFTVOICE_MODE"] = "replay"
os.environ["SHIFTVOICE_STATE_DIR"] = tempfile.mkdtemp(prefix="sv-record-")

from server.app import create_app  # noqa: E402

EXTRA_QUESTIONS = [
    "What does alarm AL-412 mean?",
    "This bolt feels different today — is that me or the part?",
    "Who is the slowest operator on this line?",
    "What is the weather tomorrow?",
]

APPROVE_SESSION = "SV-DEMO1"


def main() -> int:
    app = create_app()
    app.testing = True
    client = app.test_client()
    out: dict = {"_note": "Static replay transcript recorded from the replay-mode Flask service. "
                          "mode='replay' responses only; no API call was made.", "ask": {}}

    out["health"] = client.get("/api/health").get_json()

    cases = json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))
    questions = [c["question"] for c in cases["grounded"]] + EXTRA_QUESTIONS
    seen = set()
    for q in questions:
        key = q.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        r = client.post("/api/ask", json={"question": q})
        out["ask"][key] = r.get_json()

    # default abstain for questions nobody recorded
    r = client.post("/api/ask", json={"question": "zzz unrecorded question zzz"})
    out["ask_default"] = r.get_json()

    # Field Lens, three sample variants
    img = (ROOT / "fixtures" / "sample_log_shift_b.jpg").read_bytes()
    out["lens"] = {}
    out["draft"] = {}
    out["approve"] = {}
    for variant in ("default", "low", "conflict"):
        data = {"sample": variant}
        r = client.post("/api/lens/extract", data={**data, "image": (io.BytesIO(img), "sample_log_shift_b.jpg")},
                        content_type="multipart/form-data")
        ex = r.get_json()
        out["lens"][variant] = ex

        r = client.post("/api/log/draft", json={"extraction": ex})
        dr = r.get_json()
        out["draft"][variant] = dr

        gate = dr["gate"]
        payload = {"draft": dr["draft"], "gate": gate, "session_id": APPROVE_SESSION, "engineer_approved": False}
        r = client.post("/api/log/approve", json=payload)
        out["approve"][f"{variant}:tech"] = {"status": r.status_code, "body": r.get_json()}
        payload = {**payload, "engineer_approved": True}
        r = client.post("/api/log/approve", json=payload)
        out["approve"][f"{variant}:engineer"] = {"status": r.status_code, "body": r.get_json()}

    out["logs"] = client.get("/api/logs").get_json()

    dest = ROOT / "docs" / "demo" / "transcript.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", dest, dest.stat().st_size, "bytes")
    print("ask entries:", len(out["ask"]), "| lens:", list(out["lens"]), "| drafts:", list(out["draft"]))
    for k, v in out["approve"].items():
        print("approve", k, v["status"], (v["body"] or {}).get("error") or (v["body"] or {}).get("record", {}).get("id"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
