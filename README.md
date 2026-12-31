# ShiftVoice 2.0 — Field Lens

**A governed plant-floor work coach built on Nebius Token Factory.**

Submission for the **Nebius AI Builder Hackathon** (Devpost, Dec 18 2026 – Mar 11 2027).

> Three shifts share one assembly station. The ten minutes that matter most — the handover — are still written on
> paper. ShiftVoice turns a photograph of that paper into structured, governed records: a vision model reads the
> handwritten repair log, deterministic code decides who is allowed to post it, and a floor technician gets a
> grounded answer from the station's own documents — or an honest "I don't know".

**Demo video (2:47, 1080p, live screen recording with English narration and captions):** <https://youtu.be/yPioztDlBO4>
— recorded 2026-12-31 with the app in `SHIFTVOICE_MODE=live`; every model call in the video is a real
call to Nebius Token Factory. Proof of the recorded session: [`proof/live-session-2026-12-31/`](proof/live-session-2026-12-31/).
The narration is a synthetic neural voice; all data is synthetic.

---

## How this project uses Nebius

All model inference is a **direct runtime call to Nebius Token Factory** — `https://api.tokenfactory.nebius.com/v1/chat/completions`
(OpenAI-compatible, set in `server/config.py`). No third-party router or aggregator sits in between; the key lives only
in the server process and never in the browser.

| Role in ShiftVoice | Model (Nebius Token Factory model ID) | Model details | Hosting provider | Used for |
| --- | --- | --- | --- | --- |
| **Vision reader — Field Lens** | **`nvidia/Nemotron-3.5-Super-VL`** | **NVIDIA Nemotron 3.5 Super VL**, 121B total / 12B active, FP4, 1,024K context, text+image+video input | **Nebius Token Factory** | Photo of a handwritten repair log / HMI alarm / nameplate → 13 fixed fields, each with a confidence score and the verbatim characters it read |
| Grounded answers + handover brief | `Qwen/Qwen3-30B-A3B-Instruct-2507` | Qwen3-30B-A3B-Instruct-2507, 30.5B total / 3B active, 262K context | Nebius Token Factory | Answers a technician's question from the station's 10 documents only, with citations; phrases the rule-ranked handover top-4 |
| Log draft normalisation | `nvidia/Nemotron-3_5-Lightning` | Nemotron 3.5 Lightning, 30B, 1,024K context | Nebius Token Factory | Turns a verified extraction into a CMMS order + logbook row draft (never posts it) |

**NVIDIA bonus track (Best Use of NVIDIA):** `nvidia/Nemotron-3.5-Super-VL` is the load-bearing reader of Field Lens —
the product's headline feature exists only because of it. The model version, model ID and hosting provider are shown on
screen in the app ("Model & usage" panel) and stated in the demo video.

**Other Nebius product:** Nebius AI Cloud is planned for hosting the demo during judging (see
[Deployment](#deployment)); the core AI workload itself is hosted inference on Token Factory.

---

## What it does

| Feature | What it actually does | Model / component |
| --- | --- | --- |
| **Floor · Ask** | Answers a technician's question from the station's own documents only, cites the exact document revision, and **abstains** when the sources do not hold the answer (the question goes to the team leader). | `Qwen/Qwen3-30B-A3B-Instruct-2507` via Token Factory + deterministic retrieval & citation guard |
| **Field Lens** (new in 2.0) | Photograph a handwritten repair log, HMI alarm screen, nameplate or part label → fixed fields with calibrated confidence + verbatim evidence → **lane gate**: A (one-press), B (engineer diff), C (deviation candidate). | `nvidia/Nemotron-3.5-Super-VL` via Token Factory + deterministic gate |
| **Guided repair** | Walks the plant's own AL-412 troubleshooting graph as a state machine. Guards and safety gates are evaluated in code, not by a model. | deterministic (unchanged from 1.x) |
| **Log write-back** | The extraction becomes the CMMS order + logbook row. Nothing posts itself; the lane decides who may approve. Every row carries the session id. | `nvidia/Nemotron-3_5-Lightning` via Token Factory + schema whitelist |
| **Handover brief** (API) | Ranks open carry-over items by severity/repeats/age in code, then asks the model to phrase the top four for the incoming shift. The model cannot promote an item past the deterministic ranking. | `Qwen/Qwen3-30B-A3B-Instruct-2507` + rule-ranked guard |
| **Governance** | "Rank the operators" is refused **before any model call**: the schema has no worker column. The server strips any field outside the schema from model output. | deterministic |

The design principle is **"the model proposes, code disposes"**:

* The vision model returns a confidence and the exact characters it read for every field — it is asked to say *"not
  visible"* rather than guess.
* **Code** decides the write-back lane, checks that every citation exists, forces abstention when confidence is low,
  refuses worker-scoring questions before any model call, and whitelists every key that reaches storage.
* A lane **A** record is the exception that must be earned; **B** (engineer diff) is the default.

---

## Why this is a significant update of an existing project

The hackathon accepts existing projects that were **significantly updated after the submission period opened**
(2026-12-18 10:00 PT = 2026-12-19 03:00 KST), provided the update is explained. It is:

* **Before — ShiftVoice 1.x (Dec 15–18, 2026; kept at `absz991013-blip/relay-handover/shiftvoice`):** a single static
  HTML page for the NeuraViz AI Challenge. `answer()` returned hard-coded strings after a 620 ms `setTimeout`;
  `retrieve()` was a keyword scorer; no network call existed anywhere.
* **After — ShiftVoice 2.0 "Field Lens" (all new work, from Dec 20, 2026):**
  * a Flask service (`server/app.py`) and a **direct Nebius Token Factory client** (`server/nebius_client.py`) with
    retries, `json_schema → json_object → text` fallback, a usage/cost ledger and a hard budget cap;
  * three model pipelines — vision extraction, grounded answer, log draft (+ handover brief) — with system prompts
    (`server/prompts.py`) and strict JSON schemas (`server/schemas.py`);
  * deterministic guards (`server/guard.py`), retrieval over a 10-document corpus (`server/corpus.py`,
    `server/retrieval.py`), a three-lane approval store (`server/store.py`);
  * a rewritten console (`web/`) with the new **Field Lens** screen and live Ask;
  * 75 unit/API tests, a 20-check Playwright UI smoke test, and a 27-case evaluation harness (`eval/`, `scripts/`);
  * replay fixtures (`fixtures/`) so the whole flow can be demonstrated offline — every replay response is labelled
    `mode: "replay"` / `no API call` on screen.

The only carry-over from 1.x is the domain story and the visual design tokens. Every AI function is new.

---

## Architecture

```
Browser (web/index.html + app.js)            no API key in the browser
        │  fetch /api/*
        ▼
Flask service (server/app.py)
        ├── server/pipeline.py      ask · Field Lens · log draft · approve · handover
        ├── server/nebius_client.py ──HTTPS──▶ https://api.tokenfactory.nebius.com/v1
        │                                       (direct; no router/aggregator)
        ├── server/retrieval.py     deterministic scorer over corpus.py (10 docs)
        ├── server/guard.py         citation check · abstention · lane gate · whitelists
        ├── server/store.py         approved rows (.state/approved_logs.json, no worker column)
        └── server/config.py        env settings · model registry · prices · budget cap
```

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · guards: [`docs/GUARDS.md`](docs/GUARDS.md) ·
evaluation: [`docs/EVALUATION.md`](docs/EVALUATION.md).

### Models called (Nebius Token Factory model catalog, checked 2026-12-20 and again 2026-12-31)

| Role | Model ID | Vendor | Context | Price / 1M tokens (in · cached in · out) |
| --- | --- | --- | --- | --- |
| Photo → fields (vision) | `nvidia/Nemotron-3.5-Super-VL` | NVIDIA | 1,024K | $0.30 · $0.06 · $0.90 |
| Grounded answer + handover | `Qwen/Qwen3-30B-A3B-Instruct-2507` | Qwen | 262K | $0.10 · $0.10 · $0.30 |
| Log draft normalisation | `nvidia/Nemotron-3_5-Lightning` | NVIDIA | 1,024K | $0.06 · $0.03 · $0.24 |

> Token Factory now also lists a regional endpoint (`https://api.tokenfactory.eu-south1.nebius.com/v1`). The client
> reads `NEBIUS_BASE_URL`, so either endpoint works; the default stays the global one.

---

## Quickstart

**Try it in a browser (no install):** <https://absz991013-blip.github.io/shiftvoice/demo/> — a static preview of the
same console running on recorded replay responses (labelled `REPLAY · no API call`; no key exists on that page). The
live Token Factory path runs from this repository as below.

```bash
pip install -r requirements.txt          # flask (pillow only for regenerating the sample photo)

# 1) Replay mode — no key needed; every response is labelled "no API call"
python -m server.app                     # http://127.0.0.1:8787

# 2) Live mode — calls Nebius Token Factory directly
export NEBIUS_API_KEY=...                # never commit this
export SHIFTVOICE_MODE=live
python -m server.app
```

`http://127.0.0.1:8787` opens the console: **Floor · Ask**, **Field Lens**, **Guided repair**, **Log write-back**,
**Governance**.

### Tests (all pass without any key)

```bash
python -m unittest tests.test_nebius_client tests.test_retrieval_guard tests.test_pipeline_mock tests.test_api   # 75 tests
python scripts/run_eval.py --mode replay            # 18/18 grounded + 9/9 gate cases
# Playwright UI smoke (needs a chromium that Playwright can launch):
python tests/test_ui_smoke.py                       # 20 checks, 0 console errors → proof/ui/*.png
python tests/test_static_demo.py                    # 15 checks against the static Pages demo → 0 console errors
```

### Live run (recorded 2026-12-31 — costs a few cents)

```bash
export NEBIUS_API_KEY=... SHIFTVOICE_MODE=live
python scripts/live_probe.py             # GET /v1/models + a tiny structured call on each of the 3 models → proof/live-probe-<date>.json
python scripts/run_eval.py --mode live   # real accuracy + real cost/latency → proof/eval-live-<date>.json
```

Recorded output: `proof/live-probe-2026-12-31.json`, `proof/eval-live-2026-12-31.json`, `proof/live-extract-2026-12-31.json`.

---

## HTTP API

| Method | Path | Body | Result |
| --- | --- | --- | --- |
| GET | `/api/health` | — | mode, models, budget ledger, confidence floors |
| POST | `/api/ask` | `{question}` | grounded answer + citations, or abstention (never both) |
| POST | `/api/lens/extract` | multipart `image` (+ `station`, `shift`, `note`, replay `sample`) or `{image_base64}` | fields + per-field confidence/evidence + gate |
| POST | `/api/log/draft` | `{extraction}` | CMMS order + logbook row, `posted:false`, lane |
| POST | `/api/log/approve` | `{draft, gate, session_id, engineer_approved?}` | 200 posted · 409 for lane B without engineer / lane C |
| POST | `/api/handover/brief` | `{items:[{id,severity,repeat_count,age_shifts,text}]}` | top-4 brief, filtered to rule-ranked ids |
| GET | `/api/logs` | — | last approved rows (demo store) |

## Guards (the model proposes, code disposes)

* **Retrieval floor** — if the deterministic scorer is below `0.42`, abstain **without calling the model**.
* **Citation check** — citations are 1-based source numbers; out-of-range numbers are dropped; an "answered" reply with
  no valid citation becomes an abstention (`citation_missing`).
* **Confidence floor** — answered answers below 0.42 become abstentions (`below_confidence_floor`).
* **Worker questions** — refused at schema level before any model call (`schema_refusal`); no worker column exists in
  the store or the logbook shape.
* **Lane gate** — lane A must be earned: all required fields present, every required field confidence ≥ 0.80, safety
  flag `no`, fault code in AL-TAB, no substitution wording, no instruction conflict. Anything else is B. A spec
  conflict (e.g. 38 Nm where WI-51-07 says 42 Nm; DE-118 expired 2026-11-21) is C.
* **Schema whitelist** — extraction and draft outputs pass through a key whitelist; unknown keys are discarded before
  storage.
* **Budget cap** — every call is priced from the published per-token prices into `.state/usage.json`; calls stop at
  `SHIFTVOICE_BUDGET_CAP_USD` (default $3.00) with HTTP 402.

## Cost estimate (list prices, excluding OpenAI-style server overhead)

| Call | Tokens (typical) | Cost |
| --- | --- | --- |
| Grounded answer (Qwen) | 2,200 in · 200 out | ≈ $0.0003 |
| Field Lens photo (Nemotron VL) | 3,000 in · 1,500 out (includes reasoning tokens) | ≈ $0.0023 |
| Log draft (Nemotron Lightning) | 2,500 in · 400 out | ≈ $0.00025 |

$25 Token Factory credits ≈ 700+ photo extractions plus thousands of Q&A calls. The default $3.00 budget cap protects
the credits during public demo exposure.

## Deployment

* **Demo app:** the console at `/` is served by this Flask app. For the judging window the plan is to run it on
  **Nebius AI Cloud** (small CPU-only VM) with a per-IP rate limit and the $3 budget cap, or — if the VM is not
  available — the repository + these instructions are the accepted way to try a locally run project.
* **Secrets:** `NEBIUS_API_KEY` only in the server environment. Never in `web/`, never in git.
* **Data:** every document, alarm table and sample photo is **synthetic demo data**; no third-party material.

## Repository map

```
server/       app · pipeline · nebius_client · prompts · schemas · corpus · retrieval · guard · store · config
web/          index.html · styles.css · app.js      ShiftVoice 2.0 console
tests/        test_nebius_client · test_retrieval_guard · test_pipeline_mock · test_api · test_ui_smoke · test_static_demo · fakes
fixtures/     replay.json · sample_log_shift_b.jpg (synthetic)
eval/         cases.json (18 grounded + 9 gate cases)
scripts/      live_probe.py · run_eval.py · make_sample_photo.py · record_replay_transcript.py
proof/        eval-replay-*.json · eval-live-2026-12-31.json · live-probe-2026-12-31.json · live-extract-2026-12-31.json · ui/01…12.png (20-check smoke screenshots) · live-session-2026-12-31/ (demo-video session: 9 API responses, screenshots, server-log excerpt)
fixtures/     replay.json · sample_log_shift_b.jpg · sample_log_smudged_lot.jpg · sample_log_38nm_conflict.jpg (all synthetic)
docs/         ARCHITECTURE.md · GUARDS.md · EVALUATION.md · demo/ (GitHub Pages static replay preview)
```

## Honest status (2026-12-31)

* ✅ Everything above in **replay mode** is implemented and verified (75 tests + 18/18 + 9/9 + 20 UI checks).
* ✅ **Live calls to Nebius Token Factory are executed** (2026-12-31 12:32–12:33 KST, direct to the global endpoint
  `https://api.tokenfactory.nebius.com/v1`; every call used `response_format: json_schema`):
  * `scripts/live_probe.py` → `proof/live-probe-2026-12-31.json` — `/v1/models` returned 19 models with all three
    configured IDs present; a structured call succeeded on each model: Qwen3-30B 0.7 s · $0.000007, Nemotron 3.5
    Super VL 5.5 s · $0.0017 (read the synthetic sample photo as `handwritten_log`), Nemotron 3.5 Lightning 2.6 s ·
    $0.00015.
  * `scripts/run_eval.py --mode live` → `proof/eval-live-2026-12-31.json` — **18/18 grounded · 9/9 gate**; 14 model
    calls (the other cases abstain at the retrieval floor or refuse at the schema before any call); **$0.0014** for the
    eval; 0.91–1.28 s per answer.
  * Live Field Lens extraction of the synthetic sample log → `proof/live-extract-2026-12-31.json` — 13 fields with
    evidence and confidence, lane **A**, min field confidence 0.90, 6.7 s, $0.0028 (2,563 completion tokens, 1,871 of
    them reasoning tokens).
  * Total live spend of the 2026-12-31 runs: **$0.04372** (earlier probe/eval/Field Lens run $0.0115 + the demo-video
    live session $0.0323).
* **Demo video (2026-12-31):** a 2:47 live screen recording (`https://youtu.be/yPioztDlBO4`, unlisted until submission)
  shows the live console end to end: Field Lens on the clean synthetic log (lane A, 13 fields, min confidence 0.90,
  $0.00426, 9.9 s), a smudged note (lane B — `missing_required_fields: part_lot`, 10.3 s) → Nemotron 3.5 Lightning
  draft (19.3 s, $0.00086) → engineer approval posted **WO-88215** with session SV-S1TWK, a 38 Nm note (lane C —
  `instruction_conflict: 38 Nm vs WI-51-07 Step 6 spec 42 Nm … DE-118 expired 2026-11-21`), Floor Ask (grounded
  answer with `WI-51-07 Rev C · Step 6`, `schema_refusal` with 0 model calls, `below_retrieval_floor` abstention with
  0 model calls) and the Governance view. The server now logs one INFO line per chat call
  (`POST https://api.tokenfactory.nebius.com/v1/chat/completions model=… -> 200 (… ms)`, never the key), which is
  the excerpt shown in the video. Raw session responses/screens: `proof/live-session-2026-12-31/`.
* Notes from the live run: the catalog ID for the draft model is `nvidia/Nemotron-3_5-Lightning` (underscore, while
  the display name uses a dot); the console sample code points at the regional `eu-south1` endpoint, which serves 4
  models and none of the three used here — the global endpoint serves all 19; Super VL and Lightning are reasoning
  models, so `max_tokens` must leave room for reasoning tokens (a 600-token cap returned `finish_reason: length` with
  no content).
* ⏳ Live accuracy of `Nemotron 3.5 Super VL` on real handwritten logs is untested; the only photo read so far is one
  synthetic English log. The gate is designed so that "I don't know" (lane B/C) is a first-class output.
* The performance figures from the 1.x concept (e.g. "cut line failures 30% → 6%") are the author's past experience on
  another line and are not measurements of this software.

## License

MIT — see [LICENSE](LICENSE).
