# Evaluation

Two harnesses exist: an offline **replay** run (no key needed; results are not model measurements) and a **live** run
(real calls to Nebius Token Factory). `scripts/run_eval.py` selects the mode and writes a JSON report to `proof/`.

## What is measured

1. **Grounded answers (18 cases, `eval/cases.json → grounded`)** — for each question, does the pipeline answer with a
   valid citation, abstain, or refuse at the schema?
   * **13 should answer** (incl. two Korean questions, a bolt-feel symptom, alarm meaning, torque trace, calibration
     expiry, J2 safety confirmation, the unknown-alarm procedure, DE-118, joint gap, flat trace, last relay
     replacement);
   * **1 should be refused** at the schema (worker ranking — no model call);
   * **4 should abstain** (weather; a part number not in the corpus; an M8 torque limit from another line; alarm
     AL-417 that is not in the alarm table).
2. **Lane gate (9 deterministic cases, `eval/cases.json → gate_cases`)** — the write-back lane for synthetic
   extractions:
   * E01 clean entry → **A**
   * E02 part lot missing → **B**
   * E03 cause confidence 0.55 → **B**
   * E04 safety flag yes → **B**
   * E05 poor handwriting → **B**
   * E06 38 Nm vs WI-51-07's 42 Nm → **C**
   * E07 unknown alarm code AL-999 → **B**
   * E08 alternate part substituted → **B**
   * E09 42 Nm in the measurement (matches the spec) → **A**

## Replay run — 2026-12-20, re-run 2026-12-31 (`proof/eval-replay-2026-12-20.json`, `proof/eval-replay-2026-12-31.json`)

| Metric | Result |
| --- | --- |
| Grounded cases passed | **18 / 18** |
| Lane gate cases passed | **9 / 9** |
| Cost | $0.00 (no model calls — replay fixtures) |

Unit and API tests: **75 / 75**. Playwright UI smoke: **20 / 20** checks, 0 console errors (`proof/ui/01…12.png`).
Static Pages demo smoke (`tests/test_static_demo.py`): **15 / 15** checks, 0 console errors.

> Replay mode answers from recorded fixtures. It proves the pipeline, guards and UI behave as specified; it is **not**
> a measurement of model accuracy. Every replay response is labelled `mode: "replay"` and `no API call`.

## Live run — 2026-12-31 (`proof/eval-live-2026-12-31.json`)

Direct calls to Nebius Token Factory (global endpoint, `response_format: json_schema`), with the API key in the vault:

| Metric | Result |
| --- | --- |
| Grounded cases passed | **18 / 18** |
| Lane gate cases passed | **9 / 9** |
| Model calls | 14 of 18 (3 abstain at the retrieval floor and 1 is refused at the schema, before any call) |
| Cost | **$0.0014** for the 14 calls (the report's `total_cost_usd` of $0.0087 is the ledger's running total, which includes the probe run) |
| Latency per answer | 0.91 – 1.28 s (mean 1.04 s) |
| Answers' confidence | 0.95 – 1.00; abstentions: `below_retrieval_floor` ×3, `model_abstained` ×1 (AL-417), `schema_refusal` ×1 |

Supporting live records from the same run:

* `proof/live-probe-2026-12-31.json` — `/v1/models` lists 19 models with all three configured IDs; a tiny `json_schema`
  call passed on each model (Qwen3-30B 0.7 s · $0.000007; Nemotron 3.5 Super VL 5.5 s · $0.0017; Nemotron 3.5
  Lightning 2.6 s · $0.00015).
* `proof/live-extract-2026-12-31.json` — live Field Lens extraction of the synthetic sample photo: 13 fields with
  value/confidence/evidence → lane **A** (min field confidence 0.90), 6.7 s, $0.0028.

Still open: vision accuracy on 10–15 real/synthetic handwritten logs (per-field accuracy, and whether confidence below
0.8 really predicts errors). Failures are recorded, not hidden.

## What the results are used for

The measured numbers (accuracy, cost, latency) go into the README, the Devpost description and the demo video, with
"replay" and "live" kept clearly apart.
