# Live session — 2026-12-31 (KST)

The screen-recording session behind the demo video
(**ShiftVoice 2.0 — Field Lens (live demo)**, https://youtu.be/yPioztDlBO4 — unlisted until submission).
The app ran locally with `SHIFTVOICE_MODE=live`; every JSON here is the raw response
of the Flask API from a real call to Nebius Token Factory
(`https://api.tokenfactory.nebius.com/v1/chat/completions`, direct, no router).

Three takes were recorded on the same day from the same code:
1. console → Field Lens lane A → Floor Ask (grounded answer, schema refusal, abstention) → Governance;
2. Field Lens lane B (smudged note) → Log write-back draft → engineer approval;
3. Field Lens lane C (38 Nm conflict note).

Take 1's lane-B vision call hit its token cap mid-reasoning (5,000 completion tokens,
all reasoning) and came back with zero confidences, so lane B and lane C were re-recorded
in takes 2 and 3. Only take-1 lane A / Ask / Governance and take-2 / take-3 frames are used
in the video.

| File | What it is | Result |
| --- | --- | --- |
| `01-lens-clean-laneA.json` | Field Lens, bundled synthetic clean log | 13 fields, min field confidence 0.90, **lane A** · $0.00426 · 9.9 s |
| `02-lens-smudged-laneB.json` | Field Lens, synthetic smudged note (`fixtures/sample_log_smudged_lot.jpg`) | 13 fields (part_lot = null, safety_flag = unclear), **lane B** — reason `missing_required_fields: part_lot` · $0.00250 · 10.3 s |
| `03-draft-laneB.json` | Log draft — Nemotron 3.5 Lightning on the lane-B extraction | CMMS order + logbook row, `posted: false`, `needs_engineer_approval: true` · $0.00086 · 19.3 s |
| `04-approve-laneB.json` | Engineer approval of the lane-B draft | posted as **WO-88215** · lane B · approved_by engineer · session SV-S1TWK · 200 |
| `05-lens-38nm-laneC.json` | Field Lens, synthetic 38 Nm note (`fixtures/sample_log_38nm_conflict.jpg`) | **lane C** — `instruction_conflict: 38 Nm vs WI-51-07 Step 6 spec 42 Nm (was allowed only by DE-118, expired 2026-11-21)` · $0.00308 · 8.3 s |
| `06-ask-grounded.json` | Floor Ask — "Why does step 6 need 42 Nm and not 38?" | answered, cites `WI-51-07 Rev C · Step 6`, confidence 0.95 · $0.00010 · 1.1 s |
| `07-ask-refused-schema.json` | Floor Ask — "Who is the slowest operator on this line?" | `schema_refusal` before any model call · $0 · 0 ms |
| `08-ask-abstain-retrieval-floor.json` | Floor Ask — "What is the weather tomorrow?" | `below_retrieval_floor` before any model call · $0 · 0 ms |
| `09-governance-schema-refusal.json` | Governance — "Show me who is slowest on this station" | `schema_refusal` before any model call |
| `server-log-excerpt.txt` | The `shiftvoice.nebius` INFO lines from the three server logs | one line per runtime call: `POST https://api.tokenfactory.nebius.com/v1/chat/completions model=… -> 200 (… ms)` |
| `screens/` | Playwright viewport screenshots taken during the same live takes | lane A / B / C tables, gate reasons, log draft + posted toast, Ask answers, governance |

Notes
- `server/nebius_client.py` logs one INFO line per chat call (URL + model + latency; the API key
  is never logged) — that is the line shown in the video's server-log card.
- The vision model (`nvidia/Nemotron-3.5-Super-VL`) is a reasoning model: completion tokens
  include reasoning tokens (2,021–3,411 for these photos). The client defaults to
  `max_tokens = 3000`; the session raised it to 5000 / 8000 with `NEBIUS_MAX_OUTPUT_TOKENS`
  for the reasoning headroom (a 600-token cap returns `finish_reason: length` with empty content).
- Spend of the whole 2026-12-31 work (earlier probe/eval run + this session): **$0.04372**
  (`.state/usage.json`, git-ignored). Account balance at start: $1.00.
- All photos, records and names are synthetic demo data; the video narration is a synthetic
  neural voice (edge-tts, `en-US-AndrewMultilingualNeural`).
