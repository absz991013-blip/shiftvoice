# Guards — the model proposes, code disposes

Every safety-relevant decision in ShiftVoice is made by deterministic code, not by a language model. The model is
allowed to propose values, wording and confidence; the code decides what may be stored, posted or answered.

| Guard | Where | Rule | Covered by |
| --- | --- | --- | --- |
| **Schema refusal** | `guard.is_worker_attribute_question` | Questions that rank, compare or score operators (English or Korean) are refused **before any model call** → `schema_refusal`, `no model call` | `test_retrieval_guard`, UI smoke |
| **Retrieval floor** | `pipeline.ask` | Deterministic retrieval score < 0.42 → abstain without calling the model (`below_retrieval_floor`) | `test_pipeline_mock.test_ask_low_retrieval_does_not_call_model` |
| **Citation check** | `guard.validate_grounded_answer` | Citations must be 1..k source numbers; out-of-range dropped; an answered reply with no valid citation becomes an abstention (`citation_missing`) | `test_retrieval_guard` |
| **Confidence floor** | `guard.validate_grounded_answer` | Answered reply with confidence < 0.42 → forced abstention (`below_confidence_floor`) | `test_retrieval_guard` |
| **Lane gate** | `guard.lane_for_extraction` | **C**: spec conflict (e.g. 38 Nm vs WI-51-07 Step 6's 42 Nm; DE-118 expired 2026-11-21). **B**: safety flag, missing required field, any field confidence < 0.80, unknown alarm code, substitution wording, poor handwriting, unknown document type. **A**: only when none apply | `TestLaneGate` (10 cases) |
| **Draft whitelist** | `guard.validate_log_draft` | Only allowed keys survive; missing required fields force engineer approval | `TestDraftAndHandoverGuards` |
| **Handover ranking** | `pipeline.handover_brief` | Rule score (severity + 2×repeat + 0.5×age) fixes the top-4; the model cannot promote an item or invent an id; fallback to rules | `test_handover_*` |
| **Budget cap** | `nebius_client` | Spend recorded in `usage.json`; calls stop at `SHIFTVOICE_BUDGET_CAP_USD` (default $3.00) with HTTP 402 | `test_budget_cap` |

## Why this matters for the domain

A plant-floor log is a safety record. An OCR-style "best guess" written straight into a CMMS is worse than a blank
form. ShiftVoice therefore:

* asks the vision model for a **confidence and the exact characters** behind every field;
* makes the **default outcome "needs a human"** (lane B), and only lets a record post itself on one press when every
  condition in the lane gate holds;
* flags a **specification conflict** (a note saying 38 Nm where the work instruction says 42 Nm) as lane C — a
  deviation candidate that nobody on the floor can post;
* makes **abstention a normal answer**: the technician is told "I do not know — ask the team leader" and the question
  is queued — instead of an ungrounded guess;
* refuses questions that would rank **people** at the schema level: there is no column for a worker anywhere in the
  schema, the store, or the logbook row.

## Tests that pin the behaviour

* `tests/test_retrieval_guard.py` — retrieval floor, citation validity, confidence floor, schema refusal, lane gate
  (A/B/C), draft whitelist, handover ranking.
* `tests/test_pipeline_mock.py` — the pipeline with a fake Nebius client: no model call when a guard already decides,
  forced abstention, replay/live labelling, handover fallback.
* `tests/test_api.py` — HTTP contract: 400/402/409/413/415 codes, 409 on lane B without engineer approval and on
  lane C.
* `tests/test_nebius_client.py` — direct endpoint URL, auth header, retry on 429/503, structured-output fallback,
  budget cap, usage accounting.
* `tests/test_ui_smoke.py` — 20 Playwright checks across the three demo scenarios (lane A, lane B, lane C with
  38 Nm conflict), abstention, refusal, governance — screenshots in `proof/ui/`.
