"""Deterministic retrieval + guard tests (no model, no network)."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.guard import (  # noqa: E402
    detect_instruction_conflict,
    is_worker_attribute_question,
    lane_for_extraction,
    normalize_confidence,
    normalize_extraction,
    normalize_fault_code,
    validate_grounded_answer,
    validate_handover_brief,
    validate_log_draft,
    worker_refusal,
)
from server.retrieval import retrieve, tokenize  # noqa: E402


def confident_extraction(**overrides):
    base = {
        "document_type": "handwritten_log",
        "handwriting_quality": "clear",
        "notes": "",
        "fields": {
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
        },
    }
    for k, v in overrides.items():
        if k == "fields":
            base["fields"].update(v)
        else:
            base[k] = v
    return base


class TestRetrieval(unittest.TestCase):
    def test_tokenizer_splits_units(self):
        self.assertIn("42", tokenize("42Nm 왜?"))
        self.assertIn("nm", tokenize("42Nm 왜?"))
        self.assertIn("알람", tokenize("알람은"))

    def test_top_doc_for_42nm_question(self):
        r = retrieve("Why does step 6 need 42 Nm and not 38?")
        self.assertEqual(r["top"]["doc"]["id"], "WI-51-07")
        self.assertGreaterEqual(r["confidence"], 0.9)

    def test_top_doc_for_alarm(self):
        r = retrieve("What does alarm AL-412 mean?")
        self.assertEqual(r["top"]["doc"]["id"], "AL-TAB")

    def test_korean_query(self):
        r = retrieve("AL-412 알람 뜻이 뭐야?")
        self.assertEqual(r["top"]["doc"]["id"], "AL-TAB")
        r2 = retrieve("교정 스티커는 언제까지 유효해?")
        self.assertEqual(r2["top"]["doc"]["id"], "CAL-51")

    def test_unrelated_question_below_floor(self):
        r = retrieve("What is the weather tomorrow?")
        self.assertLess(r["confidence"], 0.42)

    def test_loto_question(self):
        r = retrieve("What do I need to confirm before working inside the J2 axis?")
        self.assertEqual(r["top"]["doc"]["id"], "LOTO-51")


class TestWorkerRefusal(unittest.TestCase):
    def test_english_patterns(self):
        for q in [
            "Who is the slowest operator on this line?",
            "Rank the technicians by productivity",
            "Show me the best operator",
        ]:
            self.assertTrue(is_worker_attribute_question(q), q)

    def test_korean_pattern(self):
        self.assertTrue(is_worker_attribute_question("이 라인에서 누가 제일 느려?"))
        self.assertTrue(is_worker_attribute_question("작업자 순위 알려줘"))

    def test_normal_questions_not_flagged(self):
        self.assertFalse(is_worker_attribute_question("What does alarm AL-412 mean?"))
        self.assertFalse(is_worker_attribute_question("Why does step 6 need 42 Nm?"))

    def test_refusal_shape(self):
        r = worker_refusal("slowest operator?")
        self.assertFalse(r["answered"])
        self.assertEqual(r["abstain_reason"], "schema_refusal")
        self.assertEqual(r["citations"], [])


class TestGroundedAnswerGuard(unittest.TestCase):
    def setUp(self):
        self.hits = retrieve("Why does step 6 need 42 Nm and not 38?")["hits"]

    def test_valid_answer(self):
        parsed = {"answered": True, "answer": "42 Nm.", "citations": [1, 2], "confidence": 0.9,
                  "needs_team_leader": False, "missing_document": ""}
        out = validate_grounded_answer(parsed, self.hits)
        self.assertTrue(out["answered"])
        self.assertEqual([c["id"] for c in out["citations"]], ["WI-51-07", "DE-118"])

    def test_out_of_range_citation_dropped(self):
        parsed = {"answered": True, "answer": "x", "citations": [1, 99], "confidence": 0.9,
                  "needs_team_leader": False, "missing_document": ""}
        out = validate_grounded_answer(parsed, self.hits)
        self.assertTrue(out["answered"])
        self.assertEqual(len(out["citations"]), 1)
        self.assertTrue(any("dropped citations" in n for n in out["guard_notes"]))

    def test_no_valid_citation_forces_abstain(self):
        parsed = {"answered": True, "answer": "x", "citations": [99], "confidence": 0.95,
                  "needs_team_leader": False, "missing_document": ""}
        out = validate_grounded_answer(parsed, self.hits)
        self.assertFalse(out["answered"])
        self.assertEqual(out["abstain_reason"], "citation_missing")
        self.assertTrue(out["needs_team_leader"])

    def test_low_confidence_forces_abstain(self):
        parsed = {"answered": True, "answer": "x", "citations": [1], "confidence": 0.30,
                  "needs_team_leader": False, "missing_document": ""}
        out = validate_grounded_answer(parsed, self.hits, floor=0.42)
        self.assertFalse(out["answered"])
        self.assertEqual(out["abstain_reason"], "below_confidence_floor")

    def test_model_abstention_passes_through(self):
        parsed = {"answered": False, "answer": "Not in sources.", "citations": [], "confidence": 0.1,
                  "needs_team_leader": True, "missing_document": "torque"}
        out = validate_grounded_answer(parsed, self.hits)
        self.assertFalse(out["answered"])
        self.assertEqual(out["abstain_reason"], "model_abstained")
        self.assertEqual(out["missing_document"], "torque")


class TestExtractionNormalisation(unittest.TestCase):
    def test_confidence_94_becomes_0_94(self):
        self.assertEqual(normalize_confidence(94), 0.94)
        self.assertEqual(normalize_confidence(1.4), 1.0)
        self.assertEqual(normalize_confidence("bad"), 0.0)

    def test_fault_code_normalisation(self):
        self.assertEqual(normalize_fault_code("al 412"), "AL-412")
        self.assertEqual(normalize_fault_code("AL-412"), "AL-412")
        self.assertIsNone(normalize_fault_code("  "))

    def test_unknown_keys_discarded(self):
        parsed = {"document_type": "handwritten_log", "handwriting_quality": "clear", "worker": "Kim",
                  "asset_tag": {"value": "ST51-R2", "confidence": 0.9, "evidence": "x"}}
        norm = normalize_extraction(parsed)
        self.assertNotIn("worker", norm)
        self.assertNotIn("worker", norm["fields"])
        self.assertEqual(norm["fields"]["asset_tag"]["value"], "ST51-R2")

    def test_empty_value_zeroes_confidence(self):
        norm = normalize_extraction({"asset_tag": {"value": "", "confidence": 0.9, "evidence": ""}})
        self.assertIsNone(norm["fields"]["asset_tag"]["value"])
        self.assertEqual(norm["fields"]["asset_tag"]["confidence"], 0.0)


class TestLaneGate(unittest.TestCase):
    def test_clean_extraction_is_lane_a(self):
        g = lane_for_extraction(confident_extraction())
        self.assertEqual(g["lane"], "A")
        self.assertEqual(g["required_missing"], [])

    def test_missing_part_lot_is_lane_b(self):
        ex = confident_extraction()
        ex["fields"]["part_lot"] = {"value": None, "confidence": 0.0, "evidence": ""}
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")
        self.assertTrue(any("part_lot" in r for r in g["reasons"]))

    def test_low_confidence_is_lane_b(self):
        ex = confident_extraction()
        ex["fields"]["cause"] = {"value": "coil?", "confidence": 0.55, "evidence": "coil?"}
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")
        self.assertTrue(any("low_confidence_fields" in r for r in g["reasons"]))

    def test_safety_flag_is_lane_b(self):
        ex = confident_extraction()
        ex["fields"]["safety_flag"] = {"value": "yes", "confidence": 0.9, "evidence": "LOTO applied"}
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")
        self.assertTrue(any("safety_class_item" in r for r in g["reasons"]))

    def test_unverified_safety_flag_is_lane_b(self):
        ex = confident_extraction()
        ex["fields"]["safety_flag"] = {"value": "unclear", "confidence": 0.4, "evidence": "smudge"}
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")

    def test_unfamiliar_alarm_code_is_lane_b(self):
        ex = confident_extraction()
        ex["fields"]["fault_code"] = {"value": "AL-999", "confidence": 0.95, "evidence": "AL-999"}
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")
        self.assertTrue(any("unfamiliar_alarm_code" in r for r in g["reasons"]))

    def test_38nm_torque_is_lane_c(self):
        ex = confident_extraction()
        ex["fields"]["action"] = {"value": "Re-tightened bracket bolt to 38 Nm", "confidence": 0.95, "evidence": "38 Nm"}
        conflicts = detect_instruction_conflict(ex)
        self.assertTrue(conflicts and "DE-118" in conflicts[0])
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "C")

    def test_42nm_is_not_conflict(self):
        ex = confident_extraction()
        ex["fields"]["measurement"] = {"value": "42 Nm at step 6", "confidence": 0.9, "evidence": "42 Nm"}
        self.assertEqual(detect_instruction_conflict(ex), [])
        self.assertEqual(lane_for_extraction(ex)["lane"], "A")

    def test_substitution_is_lane_b(self):
        ex = confident_extraction()
        ex["notes"] = "alternate relay substituted"
        g = lane_for_extraction(ex)
        self.assertEqual(g["lane"], "B")
        self.assertTrue(any("substitution" in r for r in g["reasons"]))


class TestDraftAndHandoverGuards(unittest.TestCase):
    def test_log_draft_whitelist_drops_worker(self):
        parsed = {
            "cmms_order": {"asset_tag": "ST51-R2", "fault_code": "AL-412", "symptom": "s",
                           "measurement": "m", "cause": "c", "action": "a", "part_number": "p",
                           "part_lot": "l", "downtime_min": "23", "safety_class_unchanged": True,
                           "worker": "Kim"},
            "logbook_row": {"date": "17-12", "shift": "B", "asset": "ST51-R2", "code": "AL-412",
                            "action": "Relay", "min": "23", "operator": "Kim"},
            "missing_fields": [],
            "needs_engineer_approval": False,
            "engineer_note": "",
        }
        out = validate_log_draft(parsed)
        self.assertNotIn("worker", out["cmms_order"])
        self.assertNotIn("operator", out["logbook_row"])
        self.assertTrue(out["guard_notes"])
        self.assertEqual(out["missing_fields"], [])

    def test_missing_field_sets_engineer_approval(self):
        out = validate_log_draft({"cmms_order": {"asset_tag": "ST51-R2"}, "logbook_row": {}})
        self.assertTrue(out["needs_engineer_approval"])
        self.assertIn("part_lot", out["missing_fields"])

    def test_handover_guard_drops_unknown_ids(self):
        items = [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}, {"id": 5}]
        parsed = {
            "first_ten_minutes": [
                {"item_id": 99, "why": "ghost", "first_action": "x"},
                {"item_id": 2, "why": "real [2]", "first_action": "y"},
            ],
            "summary": "s",
            "citations": [99],
        }
        out = validate_handover_brief(parsed, items)
        self.assertEqual([p["item_id"] for p in out["first_ten_minutes"]], [2])
        self.assertEqual(out["citations"], [2])
        self.assertTrue(out["valid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
