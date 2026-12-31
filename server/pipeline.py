"""Service layer: live (Nebius Token Factory) and replay (recorded) pipelines.

Live mode calls Nebius Token Factory directly:
  * nvidia/Nemotron-3.5-Super-VL        — Field Lens photo → structured fields
  * Qwen/Qwen3-30B-A3B-Instruct-2507    — grounded answers + handover brief
  * nvidia/Nemotron-3.5-Lightning       — CMMS / logbook draft normalisation

Replay mode uses recorded fixtures and labels every response mode="replay",
so the app never presents sample data as a live model result.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import prompts
from .config import MODEL_REGISTRY, Settings
from .guard import (
    is_worker_attribute_question,
    lane_for_extraction,
    normalize_extraction,
    validate_grounded_answer,
    validate_handover_brief,
    validate_log_draft,
    worker_refusal,
)
from .nebius_client import NebiusClient, NebiusError
from .retrieval import retrieve
from .schemas import (
    EXTRACTION_SCHEMA,
    GROUNDED_ANSWER_SCHEMA,
    HANDOVER_BRIEF_SCHEMA,
    LOG_DRAFT_SCHEMA,
)
from .store import Store

HOSTING_PROVIDER = "Nebius Token Factory"
VISION_MODEL_VERSION = "NVIDIA Nemotron 3.5 Super VL — nvidia/Nemotron-3.5-Super-VL (120B total / 12B active, FP4)"


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail or {}


class Service:
    def __init__(self, settings: Settings, client: NebiusClient | None = None):
        self.settings = settings
        self.fixtures = self._load_fixtures(settings.fixtures_dir)
        self.store = Store(settings.state_dir)
        self.client = client
        if self.client is None and settings.mode == "live" and settings.has_key:
            self.client = NebiusClient(
                api_key=settings.api_key,
                base_url=settings.base_url,
                timeout=settings.request_timeout,
                max_retries=settings.max_retries,
                budget_cap_usd=settings.budget_cap_usd,
                usage_path=str(settings.state_dir / "usage.json"),
            )

    # ------------------------------------------------------------------ util
    @staticmethod
    def _load_fixtures(fixtures_dir: Path) -> dict:
        path = Path(fixtures_dir) / "replay.json"
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {"grounded_answers": [], "extractions": {}, "log_draft": {}, "handover_brief": {}}

    @property
    def live(self) -> bool:
        return self.client is not None

    @property
    def mode(self) -> str:
        return "live" if self.live else "replay"

    def _today(self) -> str:
        return os.environ.get("SHIFTVOICE_TODAY") or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _extra(self) -> dict | None:
        if self.settings.reasoning_effort:
            return {"reasoning_effort": self.settings.reasoning_effort}
        return None

    def _require_live(self) -> None:
        if not self.live:
            raise ServiceError(
                "no_api_key",
                "Live mode is off (NEBIUS_API_KEY is not set or SHIFTVOICE_MODE=replay). "
                "Set NEBIUS_API_KEY and SHIFTVOICE_MODE=live to call Nebius Token Factory.",
                status=503,
            )

    def _models_info(self) -> dict:
        s = self.settings
        out = {}
        for role, model_id in (("vision", s.vision_model), ("text", s.text_model), ("draft", s.draft_model)):
            info = dict(MODEL_REGISTRY.get(model_id, {"role": role, "name": model_id, "hosting_provider": HOSTING_PROVIDER}))
            info["id"] = model_id
            info["hosting_provider"] = HOSTING_PROVIDER
            out[role] = info
        return out

    def health(self) -> dict:
        budget = self.client.budget_state() if self.client else {"spent_usd": 0.0, "cap_usd": self.settings.budget_cap_usd, "calls": 0}
        return {
            "ok": True,
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": self.mode,
            "live": self.live,
            "has_key": self.settings.has_key,
            "base_url": self.settings.base_url,
            "models": self._models_info(),
            "budget": budget,
            "confidence_floor": self.settings.confidence_floor,
            "field_confidence_floor": self.settings.field_confidence_floor,
            "approved_log_count": len(self.store.list_rows()),
        }

    # ------------------------------------------------------------------ ask
    def ask(self, question: str) -> dict:
        q = (question or "").strip()
        if not q:
            raise ServiceError("empty_question", "question is required", 400)
        if len(q) > 500:
            raise ServiceError("question_too_long", "question must be 500 characters or fewer", 400)

        retrieval = retrieve(q, k=4)
        hits = retrieval["hits"]
        trace_hits = [
            {
                "n": i,
                "id": h["doc"]["id"],
                "rev": h["doc"]["rev"],
                "section": h["doc"]["sec"],
                "title": h["doc"]["title"],
                "score": h["score"],
            }
            for i, h in enumerate(hits, start=1)
        ]

        # Guard 0: schema-level refusal — no model call, no per-worker data exists.
        if is_worker_attribute_question(q):
            refusal = worker_refusal(q)
            refusal.update(
                {
                    "mode": self.mode,
                    "model": None,
                    "hosting_provider": HOSTING_PROVIDER,
                    "retrieval": {"confidence": retrieval["confidence"], "hits": trace_hits},
                    "usage": None,
                    "cost_usd": 0.0,
                    "latency_ms": 0,
                }
            )
            return refusal

        # Guard 1: deterministic retrieval floor. Below it we abstain without a call.
        if retrieval["confidence"] < self.settings.confidence_floor:
            return {
                "mode": self.mode,
                "note": "Retrieval floor not met — abstained before any model call." if self.live else "Replay sample — no API call was made.",
                "question": q,
                "answered": False,
                "answer": "Nothing in this station's documents answers that. The question is logged as an abstention and goes to the team leader.",
                "citations": [],
                "confidence": retrieval["confidence"],
                "needs_team_leader": True,
                "missing_document": "No station-51 document covers this question",
                "abstain_reason": "below_retrieval_floor",
                "guard_notes": ["retrieval confidence below floor — abstained before model call"],
                "retrieval": {"confidence": retrieval["confidence"], "hits": trace_hits},
                "model": None,
                "hosting_provider": HOSTING_PROVIDER,
                "usage": None,
                "cost_usd": 0.0,
                "latency_ms": 0,
            }

        if not self.live:
            return self._ask_replay(q, retrieval, trace_hits)

        self._require_live()
        messages = [
            {"role": "system", "content": prompts.ASK_SYSTEM},
            {"role": "user", "content": prompts.ask_user_prompt(q, hits)},
        ]
        out = self.client.structured(
            self.settings.text_model,
            messages,
            GROUNDED_ANSWER_SCHEMA,
            schema_name="grounded_answer",
            temperature=self.settings.temperature,
            max_tokens=self.settings.max_output_tokens,
            extra_body=self._extra(),
            kind="ask",
        )
        final = validate_grounded_answer(out["parsed"], hits, floor=self.settings.confidence_floor)
        final.update(
            {
                "mode": "live",
                "question": q,
                "retrieval": {"confidence": retrieval["confidence"], "hits": trace_hits},
                "model": out.get("model") or self.settings.text_model,
                "hosting_provider": HOSTING_PROVIDER,
                "format_used": out.get("format_used"),
                "usage": out.get("usage"),
                "cost_usd": out.get("cost_usd"),
                "latency_ms": out.get("latency_ms"),
            }
        )
        return final

    def _ask_replay(self, q: str, retrieval: dict, trace_hits: list[dict]) -> dict:
        ql = q.lower()
        parsed = None
        for entry in self.fixtures.get("grounded_answers", []):
            if any(k.lower() in ql for k in entry.get("match", [])):
                parsed = entry.get("response")
                break
        if parsed is None:
            parsed = self.fixtures.get("default_abstain", {"answered": False, "answer": "", "citations": [], "confidence": 0.0})
        final = validate_grounded_answer(parsed, retrieval["hits"], floor=self.settings.confidence_floor)
        final.update(
            {
                "mode": "replay",
                "note": "Recorded sample response — no API call was made.",
                "question": q,
                "retrieval": {"confidence": retrieval["confidence"], "hits": trace_hits},
                "model": "replay/sample",
                "hosting_provider": HOSTING_PROVIDER,
                "usage": None,
                "cost_usd": 0.0,
                "latency_ms": 0,
            }
        )
        return final

    # ------------------------------------------------------------------ lens
    def extract_log(self, image_bytes: bytes, mime: str, context: dict | None = None) -> dict:
        context = context or {}
        if not image_bytes:
            raise ServiceError("missing_image", "an image file is required", 400)
        if len(image_bytes) > self.settings.max_image_bytes:
            raise ServiceError("image_too_large", f"image exceeds {self.settings.max_image_bytes} bytes", 413)
        if mime not in ("image/jpeg", "image/jpg", "image/png", "image/webp"):
            raise ServiceError("unsupported_image_type", "image must be JPEG, PNG or WebP", 415)

        if not self.live:
            variant = str(context.get("sample") or "default").strip().lower()
            parsed = (self.fixtures.get("extractions") or {}).get(variant) or self.fixtures["extractions"]["default"]
            out = None
        else:
            self._require_live()
            ctx_text = ", ".join(
                p for p in [context.get("station"), context.get("shift"), context.get("note")] if p
            ) or "station 51, line 2"
            out = self.client.vision(
                self.settings.vision_model,
                system_prompt=prompts.lens_system_prompt(ctx_text, self._today()),
                user_prompt=prompts.lens_user_prompt(context),
                schema=EXTRACTION_SCHEMA,
                schema_name="field_lens_extraction",
                image_bytes=image_bytes,
                mime=mime,
                temperature=0.0,
                max_tokens=self.settings.max_output_tokens,
                extra_body=self._extra(),
            )
            parsed = out["parsed"]

        norm = normalize_extraction(parsed)
        gate = lane_for_extraction(norm, field_floor=self.settings.field_confidence_floor)
        result = {
            "extraction_id": "EX-" + uuid.uuid4().hex[:8].upper(),
            "mode": self.mode,
            "document_type": norm["document_type"],
            "handwriting_quality": norm["handwriting_quality"],
            "notes": norm["notes"],
            "fields": norm["fields"],
            "gate": gate,
            "model": (out.get("model") if out else "replay/sample"),
            "model_version": VISION_MODEL_VERSION,
            "hosting_provider": HOSTING_PROVIDER,
            "usage": out.get("usage") if out else None,
            "cost_usd": out.get("cost_usd") if out else 0.0,
            "latency_ms": out.get("latency_ms") if out else 0,
        }
        if not out:
            result["note"] = "Recorded sample extraction — no API call was made."
        return result

    # ------------------------------------------------------------------ log draft
    def draft_log(self, extraction: dict) -> dict:
        if not isinstance(extraction, dict) or not isinstance(extraction.get("fields"), dict):
            raise ServiceError("bad_extraction", "extraction.fields is required", 400)
        norm = normalize_extraction(extraction)
        gate = lane_for_extraction(norm, field_floor=self.settings.field_confidence_floor)
        if not self.live:
            parsed = self.fixtures.get("log_draft") or {}
            out = None
        else:
            self._require_live()
            messages = [
                {"role": "system", "content": prompts.DRAFT_SYSTEM},
                {"role": "user", "content": prompts.draft_user_prompt(norm)},
            ]
            out = self.client.structured(
                self.settings.draft_model,
                messages,
                LOG_DRAFT_SCHEMA,
                schema_name="log_draft",
                temperature=0.0,
                max_tokens=self.settings.max_output_tokens,
                extra_body=self._extra(),
                kind="draft",
            )
            parsed = out["parsed"]

        draft = validate_log_draft(parsed)
        if gate["lane"] != "A":
            draft["needs_engineer_approval"] = True
        if gate["lane"] == "C" and not draft.get("engineer_note"):
            draft["engineer_note"] = gate["reasons"][0] if gate["reasons"] else "instruction conflict"
        result = {
            "mode": self.mode,
            "draft": draft,
            "gate": gate,
            "posted": False,
            "model": (out.get("model") if out else "replay/sample"),
            "hosting_provider": HOSTING_PROVIDER,
            "usage": out.get("usage") if out else None,
            "cost_usd": out.get("cost_usd") if out else 0.0,
            "latency_ms": out.get("latency_ms") if out else 0,
        }
        if not out:
            result["note"] = "Recorded sample draft — no API call was made."
        return result

    def approve_log(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ServiceError("bad_payload", "JSON body required", 400)
        draft = payload.get("draft")
        gate = payload.get("gate") or {}
        lane = str(gate.get("lane") or payload.get("lane") or "").upper()
        if lane not in ("A", "B", "C"):
            raise ServiceError("unknown_lane", "gate.lane must be A, B or C", 400)
        if not isinstance(draft, dict) or not isinstance(draft.get("cmms_order"), dict):
            raise ServiceError("bad_draft", "draft is required", 400)
        clean = validate_log_draft(draft)
        engineer_approved = bool(payload.get("engineer_approved"))
        if lane == "C":
            raise ServiceError(
                "deviation_review_required",
                "Lane C is a deviation candidate: an engineer must review it. Nothing was posted.",
                status=409,
                detail={"gate": gate},
            )
        if lane == "B" and not engineer_approved:
            raise ServiceError(
                "engineer_approval_required",
                "Lane B requires the maintenance engineer's approval. Nothing was posted.",
                status=409,
                detail={"gate": gate},
            )
        record = self.store.add_approved(
            {
                "id": self.store.next_work_order(),
                "lane": lane,
                "session_id": str(payload.get("session_id") or "SV-DEMO"),
                "cmms_order": clean["cmms_order"],
                "logbook_row": clean["logbook_row"],
                "approved_by": "engineer" if lane == "B" else "technician",
                "engineer_note": clean.get("engineer_note", ""),
                "source": {"mode": self.mode, "models": [self.settings.draft_model, self.settings.vision_model]},
            }
        )
        return {"mode": self.mode, "posted": True, "record": record}

    # ------------------------------------------------------------------ handover
    def handover_brief(self, items: list[dict]) -> dict:
        if not isinstance(items, list) or not items:
            raise ServiceError("empty_items", "items must be a non-empty list", 400)
        if len(items) > 30:
            raise ServiceError("too_many_items", "at most 30 items", 400)
        clean_items = []
        for raw in items:
            if not isinstance(raw, dict):
                continue
            try:
                iid = int(raw["id"])
            except Exception:
                continue
            clean_items.append(
                {
                    "id": iid,
                    "severity": float(raw.get("severity") or 5),
                    "repeat_count": int(raw.get("repeat_count") or 0),
                    "age_shifts": int(raw.get("age_shifts") or 0),
                    "asset": str(raw.get("asset") or ""),
                    "code": str(raw.get("code") or ""),
                    "text": str(raw.get("text") or ""),
                }
            )
        if not clean_items:
            raise ServiceError("empty_items", "no valid items with an integer id", 400)

        def rank_score(it: dict) -> float:
            return it["severity"] + it["repeat_count"] * 2.0 + it["age_shifts"] * 0.5

        ranked = sorted(clean_items, key=rank_score, reverse=True)
        ranked_ids = [it["id"] for it in ranked[:4]]

        if not self.live:
            parsed = self.fixtures.get("handover_brief") or {}
            out = None
        else:
            self._require_live()
            messages = [
                {"role": "system", "content": prompts.HANDOVER_SYSTEM},
                {"role": "user", "content": prompts.handover_user_prompt(ranked)},
            ]
            out = self.client.structured(
                self.settings.text_model,
                messages,
                HANDOVER_BRIEF_SCHEMA,
                schema_name="handover_brief",
                temperature=0.2,
                max_tokens=self.settings.max_output_tokens,
                extra_body=self._extra(),
                kind="handover",
            )
            parsed = out["parsed"]

        brief = validate_handover_brief(parsed, clean_items)
        # The deterministic ranking is the authority: the model can phrase and
        # reorder the top four, but cannot promote an item outside it.
        if brief["valid"]:
            brief["first_ten_minutes"] = [
                p for p in brief["first_ten_minutes"] if p["item_id"] in ranked_ids
            ]
            brief["first_ten_minutes"].sort(
                key=lambda p: ranked_ids.index(p["item_id"]) if p["item_id"] in ranked_ids else 99
            )
        if not brief["first_ten_minutes"]:
            brief["first_ten_minutes"] = [
                {
                    "item_id": iid,
                    "why": "Rule-ranked carry-over item (severity, repeats, age).",
                    "first_action": "Review the open item with the incoming shift.",
                }
                for iid in ranked_ids
            ]
            brief["generated_by"] = "rules_fallback"
        else:
            brief["generated_by"] = "model"
        brief["citations"] = sorted(set(brief["citations"]) & set(ranked_ids)) if brief["citations"] else list(ranked_ids)
        result = {
            "mode": self.mode,
            "brief": brief,
            "ranked_ids": ranked_ids,
            "ranking_scores": [{"id": it["id"], "score": rank_score(it)} for it in ranked],
            "model": (out.get("model") if out else "replay/sample"),
            "hosting_provider": HOSTING_PROVIDER,
            "usage": out.get("usage") if out else None,
            "cost_usd": out.get("cost_usd") if out else 0.0,
            "latency_ms": out.get("latency_ms") if out else 0,
        }
        if not out:
            result["note"] = "Recorded sample brief — no API call was made."
        return result
