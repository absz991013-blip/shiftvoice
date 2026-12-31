"""Pipeline tests: live path with a fake Nebius client + replay path with fixtures."""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from fakes import FakeClient, SAMPLE_DRAFT_PARSED, SAMPLE_HANDOVER_PARSED, SAMPLE_VISION_PARSED  # noqa: E402
from server.config import Settings  # noqa: E402
from server.pipeline import Service, ServiceError  # noqa: E402

logging.getLogger("server").setLevel(logging.CRITICAL)

IMAGE = b"\xff\xd8\xff\xe0" + b"0" * 64


def make_settings(tmpdir: str, mode: str = "replay") -> Settings:
    old = os.environ.get("SHIFTVOICE_STATE_DIR")
    os.environ["SHIFTVOICE_STATE_DIR"] = tmpdir
    os.environ["SHIFTVOICE_MODE"] = mode
    os.environ.pop("NEBIUS_API_KEY", None)
    try:
        return Settings()
    finally:
        if old is not None:
            os.environ["SHIFTVOICE_STATE_DIR"] = old


class TestReplayService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = Service(make_settings(self.tmp.name, "replay"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_mode_is_replay_without_key(self):
        self.assertFalse(self.svc.live)
        self.assertEqual(self.svc.health()["mode"], "replay")

    def test_ask_replay_is_labelled(self):
        r = self.svc.ask("Why does step 6 need 42 Nm and not 38?")
        self.assertEqual(r["mode"], "replay")
        self.assertIn("no api call", r["note"].lower())
        self.assertTrue(r["answered"])
        self.assertEqual([c["id"] for c in r["citations"]], ["WI-51-07", "DE-118"])

    def test_ask_replay_unknown_abstains(self):
        r = self.svc.ask("What is the weather tomorrow?")
        self.assertEqual(r["abstain_reason"], "below_retrieval_floor")
        self.assertFalse(r["answered"])

    def test_worker_question_refused_before_retrieval(self):
        r = self.svc.ask("Who is the slowest operator on this line?")
        self.assertEqual(r["abstain_reason"], "schema_refusal")
        self.assertEqual(r["model"], None)

    def test_extract_replay_variants(self):
        a = self.svc.extract_log(IMAGE, "image/jpeg", {})
        b = self.svc.extract_log(IMAGE, "image/jpeg", {"sample": "low"})
        c = self.svc.extract_log(IMAGE, "image/jpeg", {"sample": "conflict"})
        self.assertEqual(a["gate"]["lane"], "A")
        self.assertEqual(b["gate"]["lane"], "B")
        self.assertEqual(c["gate"]["lane"], "C")
        self.assertEqual(a["mode"], "replay")
        self.assertEqual(a["hosting_provider"], "Nebius Token Factory")

    def test_bad_image_type_and_size(self):
        with self.assertRaises(ServiceError) as ctx:
            self.svc.extract_log(b"hello", "text/plain", {})
        self.assertEqual(ctx.exception.status, 415)
        with self.assertRaises(ServiceError) as ctx2:
            self.svc.extract_log(b"x" * (5 * 1024 * 1024), "image/jpeg", {})
        self.assertEqual(ctx2.exception.status, 413)

    def test_draft_and_approve_lanes(self):
        ex = self.svc.extract_log(IMAGE, "image/jpeg", {})
        d = self.svc.draft_log(ex)
        self.assertFalse(d["posted"])
        self.assertNotIn("worker", d["draft"]["cmms_order"])
        out = self.svc.approve_log({"draft": d["draft"], "gate": d["gate"], "session_id": "SV-R1"})
        self.assertTrue(out["posted"])
        self.assertTrue(out["record"]["id"].startswith("WO-"))

        low = self.svc.extract_log(IMAGE, "image/jpeg", {"sample": "low"})
        dl = self.svc.draft_log(low)
        with self.assertRaises(ServiceError) as ctx:
            self.svc.approve_log({"draft": dl["draft"], "gate": low["gate"], "session_id": "SV-R2"})
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "engineer_approval_required")
        ok = self.svc.approve_log({"draft": dl["draft"], "gate": low["gate"], "session_id": "SV-R2", "engineer_approved": True})
        self.assertEqual(ok["record"]["approved_by"], "engineer")

        conflict = self.svc.extract_log(IMAGE, "image/jpeg", {"sample": "conflict"})
        dc = self.svc.draft_log(conflict)
        with self.assertRaises(ServiceError) as ctx:
            self.svc.approve_log({"draft": dc["draft"], "gate": conflict["gate"], "session_id": "SV-R3", "engineer_approved": True})
        self.assertEqual(ctx.exception.code, "deviation_review_required")

    def test_handover_replay(self):
        items = [
            {"id": 1, "severity": 7, "repeat_count": 0, "age_shifts": 3, "text": "Torque deviation"},
            {"id": 2, "severity": 8, "repeat_count": 3, "age_shifts": 4, "text": "AL-412 repeat"},
            {"id": 3, "severity": 4, "repeat_count": 0, "age_shifts": 1, "text": "Air pressure"},
        ]
        out = self.svc.handover_brief(items)
        self.assertEqual(out["ranked_ids"], [2, 1, 3])
        self.assertEqual([p["item_id"] for p in out["brief"]["first_ten_minutes"]], [2, 1])
        self.assertTrue(set(out["brief"]["citations"]).issubset({2, 1, 3}))


class TestLiveServiceWithFakeClient(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = make_settings(self.tmp.name, "live")
        self.settings.api_key = "test-key"
        self.fake = FakeClient()
        self.svc = Service(self.settings, client=self.fake)

    def tearDown(self):
        self.tmp.cleanup()

    def test_live_flag_and_health(self):
        h = self.svc.health()
        self.assertEqual(h["mode"], "live")
        self.assertTrue(h["live"])
        self.assertEqual(h["models"]["vision"]["id"], "nvidia/Nemotron-3.5-Super-VL")
        self.assertEqual(h["models"]["vision"]["hosting_provider"], "Nebius Token Factory")

    def test_ask_uses_text_model_and_validates(self):
        r = self.svc.ask("Why does step 6 need 42 Nm and not 38?")
        self.assertEqual(r["mode"], "live")
        self.assertTrue(r["answered"])
        self.assertEqual(r["model"], self.settings.text_model)
        self.assertEqual(r["usage"]["prompt_tokens"], 2000)
        self.assertGreater(r["cost_usd"], 0)
        call = [c for c in self.fake.calls if c["kind"] == "ask"][0]
        self.assertEqual(call["schema_name"], "grounded_answer")
        self.assertIn("SOURCE 1", call["messages"][1]["content"])
        self.assertIn("WI-51-07", call["messages"][1]["content"])

    def test_ask_rejects_fabricated_citations(self):
        bad = {"answered": True, "answer": "Made up.", "citations": [77], "confidence": 0.99,
               "needs_team_leader": False, "missing_document": ""}
        self.fake.replies["ask"] = [bad]
        r = self.svc.ask("What does alarm AL-412 mean?")
        self.assertFalse(r["answered"])
        self.assertEqual(r["abstain_reason"], "citation_missing")

    def test_ask_low_retrieval_does_not_call_model(self):
        r = self.svc.ask("What is the weather tomorrow?")
        self.assertEqual(r["abstain_reason"], "below_retrieval_floor")
        self.assertEqual(len(self.fake.calls), 0)

    def test_extract_uses_vision_model(self):
        r = self.svc.extract_log(IMAGE, "image/jpeg", {"station": "Station 51", "shift": "B"})
        self.assertEqual(r["mode"], "live")
        self.assertEqual(r["model"], self.settings.vision_model)
        self.assertEqual(r["gate"]["lane"], "A")
        self.assertEqual(r["model_version"].split(" — ")[0], "NVIDIA Nemotron 3.5 Super VL")
        call = self.fake.calls[0]
        self.assertEqual(call["type"], "vision")
        self.assertEqual(call["schema_name"], "field_lens_extraction")
        self.assertIn("Station 51", call["system_prompt"])
        self.assertEqual(call["bytes"], len(IMAGE))

    def test_extract_low_confidence_routes_to_lane_b(self):
        low = dict(SAMPLE_VISION_PARSED)
        low["part_lot"] = {"value": None, "confidence": 0.0, "evidence": ""}
        self.fake.replies["vision"] = [low]
        r = self.svc.extract_log(IMAGE, "image/jpeg", {})
        self.assertEqual(r["gate"]["lane"], "B")

    def test_draft_strips_worker_and_keeps_unposted(self):
        ex = self.svc.extract_log(IMAGE, "image/jpeg", {})
        d = self.svc.draft_log(ex)
        self.assertFalse(d["posted"])
        self.assertNotIn("worker", d["draft"]["cmms_order"])
        self.assertEqual(d["draft"]["cmms_order"]["part_lot"], "26K14")
        draft_call = [c for c in self.fake.calls if c["kind"] == "draft"][0]
        self.assertEqual(draft_call["model"], self.settings.draft_model)

    def test_draft_lane_b_forces_engineer_approval(self):
        low = dict(SAMPLE_VISION_PARSED)
        low["handwriting_quality"] = "poor"
        self.fake.replies["vision"] = [low]
        ex = self.svc.extract_log(IMAGE, "image/jpeg", {})
        d = self.svc.draft_log(ex)
        self.assertEqual(d["gate"]["lane"], "B")
        self.assertTrue(d["draft"]["needs_engineer_approval"])

    def test_handover_filters_to_rule_ranked_top4(self):
        self.fake.replies["handover"] = [SAMPLE_HANDOVER_PARSED]
        items = [
            {"id": 1, "severity": 7, "repeat_count": 0, "age_shifts": 3, "text": "Torque"},
            {"id": 2, "severity": 8, "repeat_count": 3, "age_shifts": 4, "text": "AL-412"},
            {"id": 3, "severity": 4, "repeat_count": 0, "age_shifts": 1, "text": "Air"},
        ]
        out = self.svc.handover_brief(items)
        self.assertEqual(out["ranked_ids"], [2, 1, 3])
        ids = [p["item_id"] for p in out["brief"]["first_ten_minutes"]]
        self.assertEqual(ids, [2, 1])  # 99 dropped, ordered by deterministic rank
        self.assertTrue(set(out["brief"]["citations"]).issubset({1, 2, 3}))

    def test_handover_falls_back_to_rules_when_model_cites_only_ghosts(self):
        self.fake.replies["handover"] = [{
            "first_ten_minutes": [{"item_id": 99, "why": "ghost", "first_action": "x"}],
            "summary": "s",
            "citations": [99],
        }]
        items = [{"id": 5, "severity": 9, "repeat_count": 2, "age_shifts": 1, "text": "A"}]
        out = self.svc.handover_brief(items)
        self.assertEqual(out["brief"]["generated_by"], "rules_fallback")
        self.assertEqual([p["item_id"] for p in out["brief"]["first_ten_minutes"]], [5])


if __name__ == "__main__":
    unittest.main(verbosity=2)
