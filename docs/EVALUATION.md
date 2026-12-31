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

## Live run — pending API key

Once `NEBIUS_API_KEY` is issued:

```bash
export NEBIUS_API_KEY=... SHIFTVOICE_MODE=live
python scripts/live_probe.py          # GET /v1/models + tiny structured call per model → proof/live-probe-<date>.json
python scripts/run_eval.py --mode live  # 18 + 9 cases with real calls → proof/eval-live-<date>.json
```

Then: vision accuracy on 10–15 real/synthetic handwritten logs (per-field accuracy, and whether confidence below 0.8
really predicts errors), real cost and latency per call. Failures are recorded, not hidden.

## What the results are used for

The measured numbers (accuracy, cost, latency) go into the README, the Devpost description and the demo video, with
"replay" and "live" kept clearly apart.
