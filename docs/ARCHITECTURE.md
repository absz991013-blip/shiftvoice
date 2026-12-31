# Architecture

ShiftVoice 2.0 is a single Flask service that serves a static browser console and a small JSON API. Every model call
goes directly from the server to **Nebius Token Factory** (`https://api.tokenfactory.nebius.com/v1/chat/completions`);
the browser never holds an API key and no router or aggregator is involved.

```
Browser (web/index.html + app.js)
   │  fetch /api/*
   ▼
Flask (server/app.py)
   ├─ pipeline.py      ask · Field Lens · log draft · approve · handover brief
   ├─ nebius_client.py direct HTTPS client: retries, structured-output fallback,
   │                   usage & cost ledger, hard budget cap
   ├─ prompts.py       four system prompts (ASK · LENS · DRAFT · HANDOVER)
   ├─ schemas.py       strict JSON schemas (additionalProperties: false)
   ├─ corpus.py        10 synthetic station documents (WI, DE, AL-TAB, SOP, LI)
   ├─ retrieval.py     deterministic scorer over the corpus (Korean/English tokens)
   ├─ guard.py         citation check · abstention · schema refusal · lane gate · whitelists
   ├─ store.py         approved rows only (.state/approved_logs.json, no worker column)
   └─ config.py        env settings · model registry · prices · budget cap
```

## Request paths

### 1 · Floor · Ask (`POST /api/ask`)

```
question
  → [code] worker-attribute question?  → schema refusal, no model call (schema_refusal)
  → [code] deterministic retrieval top-4; if score < 0.42 → abstain, no model call (below_retrieval_floor)
  → [Token Factory] Qwen/Qwen3-30B-A3B-Instruct-2507, temperature 0.2, max_tokens 3000
        system = ASK_SYSTEM · user = SOURCES[1..4] + QUESTION · schema = GROUNDED_ANSWER_SCHEMA
  → [code] validate_grounded_answer
        citations ∈ 1..4 only (others dropped); 0 valid citations → forced abstention
        confidence < 0.42 → forced abstention · answered=false kept
  → response: answered · answer · citations[{id, rev, section}] · confidence ·
              abstain_reason · guard_notes · usage · cost_usd · latency_ms · mode
```

The model is told to answer in ≤ 60 words, in the language of the question, and to abstain when the sources do not
contain the answer.

### 2 · Field Lens (`POST /api/lens/extract`)

```
photo (JPEG/PNG/WebP ≤ 4 MB; multipart or base64)
  → [Token Factory] nvidia/Nemotron-3.5-Super-VL, temperature 0, max_tokens 3000,
        image_url = data:image/jpeg;base64,…
        system = LENS_SYSTEM (today's date + station/shift hints)
        schema = EXTRACTION_SCHEMA (strict, additionalProperties: false)
  → response: document_type · handwriting_quality · notes +
             13 fields, each {value, confidence, evidence}:
             station, shift, date, asset_tag, fault_code, symptom, measurement, cause,
             action, part_number, part_lot, downtime, safety_flag
  → [code] normalize_extraction: confidence 94 → 0.94, missing value → conf 0,
           fault code normalisation ("al 412" → "AL-412"), unknown keys dropped
  → [code] lane_for_extraction → lane + reasons
  → response: fields · gate{lane, reasons, min_field_confidence, required_missing} ·
              model · model_version · hosting_provider · usage · cost_usd · latency_ms
```

Prompt rules: "visibly present only", "never guess", "confidence calibrated — above 0.95 only when unambiguous",
personal names/signatures/employee numbers must not be written into any field (noted as redacted in `notes`).
The server-side whitelist enforces the same rules again.

**Lane rules (code, `guard.py`)**

* **C — deviation candidate:** the extracted text contains `<n> Nm` that differs from the WI-51-07 Step 6 spec of
  **42 Nm** (e.g. 38 Nm — the deviation DE-118 that allowed it expired 2026-11-21) → `instruction_conflict`.
* **B — engineer diff** if any of: `safety_flag` yes/unclear or safety keywords (LOTO, interlock, lockout …); unknown
  document type; poor handwriting quality; a required field missing; any field with a value below confidence 0.80;
  a fault code not in AL-TAB; substitution wording ("substitute", "alternate", "대체").
* **A — routine, one-press** only when none of the above is true. A must be earned; the default is B.

### 3 · Log write-back (`POST /api/log/draft` → `POST /api/log/approve`)

```
extraction → [re-check normalize + lane]
           → [Token Factory] nvidia/Nemotron-3_5-Lightning, temperature 0
                 schema = LOG_DRAFT_SCHEMA: cmms_order (10 keys) + logbook_row (6 columns)
                                         + missing_fields + needs_engineer_approval + engineer_note
           → [code] validate_log_draft: whitelist keys; add missing required fields;
                    needs_engineer_approval = true when anything is missing
           → posted: false is always returned ("nothing posts itself")

POST /api/log/approve {draft, gate, session_id, engineer_approved?}
   lane A → 200 · approved_by technician · WO number · row appended to .state/approved_logs.json
   lane B → 409 engineer_approval_required without engineer_approved; else 200 (approved_by engineer)
   lane C → 409 deviation_review_required (never auto-posted)
```

The stored record has **no worker/operator field** (`store.ALLOWED_RECORD_KEYS`). Every row carries the session id.

### 4 · Handover brief (`POST /api/handover/brief`)

* Input: open carry-over items `[{id, severity, repeat_count, age_shifts, asset, code, text}]`.
* **Rule score** = severity + 2 × repeat_count + 0.5 × age_shifts → top-4 `ranked_ids` fixed by code.
* `Qwen/Qwen3-30B-A3B-Instruct-2507` writes `why`, `first_action`, `summary`, `citations` for those four only
  (`HANDOVER_BRIEF_SCHEMA`). Ids the model invents are discarded; items outside the top-4 cannot be promoted; if no
  valid item survives, the brief falls back to rules (`generated_by: rules_fallback`).

### 5 · Guided repair · Governance (unchanged from 1.x, kept deterministic)

* Guided repair walks the AL-412 troubleshooting graph as a state machine; guards and safety gates are evaluated in
  code, never by a model.
* Governance: "rank the operators" is refused by a regex guard **before any model call**.

## Structured output

`nebius_client.structured()` sends `response_format: json_schema` and falls back to `json_object`, then plain `text`
if the API rejects the format with 400/422 — recording which `format_used`. Every JSON payload is parsed and validated
against the schema; a parse failure is reported as an error, never silently accepted.

## Budget and accounting

Every call is priced from the published per-token prices into `.state/usage.json`. When cumulative spend reaches
`SHIFTVOICE_BUDGET_CAP_USD` (default $3.00) the client refuses further calls with HTTP 402. Usage, cost and latency
are returned with every response and shown in the console ("Last model call", "Model & usage").

## Replay mode

With `SHIFTVOICE_MODE=replay` (the default when no key is set) the service answers from recorded fixtures in
`fixtures/replay.json`. Every response carries `mode: "replay"` and a `note` saying no API call was made; the console
shows a `REPLAY · no API call` badge. Replay results are never presented as live results.

## Privacy and data

* Everything in `corpus.py` and `fixtures/` is synthetic demo data; no third-party material.
* No worker identifier is ever sent to a model or stored; the schema has no such column.
* `NEBIUS_API_KEY` is read from the server environment only; `.env` and `.state/` are git-ignored.
