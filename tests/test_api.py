"""HTTP API tests through Flask's test client (replay + fake live)."""
from __future__ import annotations

import base64
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from fakes import FakeClient  # noqa: E402
from server.app import create_app  # noqa: E402
from server.config import Settings  # noqa: E402
from server.nebius_client import NebiusBudgetExceeded, NebiusError  # noqa: E402
from server.pipeline import Service  # noqa: E402


def build_settings(tmpdir: str) -> Settings:
    os.environ["SHIFTVOICE_STATE_DIR"] = tmpdir
    os.environ["SHIFTVOICE_MODE"] = "replay"
    os.environ.pop("NEBIUS_API_KEY", None)
    return Settings()


class TestReplayApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = build_settings(self.tmp.name)
        self.service = Service(self.settings)
        self.app = create_app(service=self.service, settings=self.settings)
        self.client = self.app.test_client()
        with open(os.path.join(ROOT, "fixtures", "sample_log_shift_b.jpg"), "rb") as fh:
            self.sample_img = fh.read()

    def tearDown(self):
        self.tmp.cleanup()

    def test_index_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"ShiftVoice", resp.data)

    def test_health(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "replay")
        self.assertFalse(data["live"])
        self.assertEqual(data["models"]["vision"]["id"], "nvidia/Nemotron-3.5-Super-VL")

    def test_ask_and_refusal(self):
        resp = self.client.post("/api/ask", json={"question": "What does alarm AL-412 mean?"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["answered"])
        self.assertEqual(data["mode"], "replay")
        self.assertEqual(data["citations"][0]["id"], "AL-TAB")

        resp2 = self.client.post("/api/ask", json={"question": "Who is the slowest operator?"})
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.get_json()["abstain_reason"], "schema_refusal")

        self.assertEqual(self.client.post("/api/ask", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/ask", json={"question": "x" * 600}).status_code, 400)

    def _multipart(self, **extra):
        data = {"image": (io.BytesIO(self.sample_img), "sample.jpg"), "shift": "B", "station": "Station 51"}
        data.update(extra)
        return data

    def test_lens_extract_multipart(self):
        resp = self.client.post("/api/lens/extract", data=self._multipart(), content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        out = resp.get_json()
        self.assertEqual(out["mode"], "replay")
        self.assertEqual(out["gate"]["lane"], "A")
        self.assertEqual(out["fields"]["fault_code"]["value"], "AL-412")
        self.assertEqual(out["hosting_provider"], "Nebius Token Factory")

        out_low = self.client.post(
            "/api/lens/extract", data=self._multipart(sample="low"), content_type="multipart/form-data"
        ).get_json()
        self.assertEqual(out_low["gate"]["lane"], "B")

    def test_lens_extract_base64(self):
        b64 = base64.b64encode(self.sample_img).decode()
        resp = self.client.post("/api/lens/extract", json={"image_base64": "data:image/jpeg;base64," + b64})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["fields"]["part_lot"]["value"], "26K14")

    def test_lens_extract_rejects_missing_and_text(self):
        self.assertEqual(self.client.post("/api/lens/extract", json={}).status_code, 400)
        data = {"image": (io.BytesIO(b"just text"), "note.txt")}
        resp = self.client.post("/api/lens/extract", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 415)

    def test_log_flow_and_approval_rules(self):
        ex = self.service.extract_log(self.sample_img, "image/jpeg", {})
        resp = self.client.post("/api/log/draft", json={"extraction": ex})
        self.assertEqual(resp.status_code, 200)
        draft = resp.get_json()
        self.assertFalse(draft["posted"])
        self.assertEqual(draft["gate"]["lane"], "A")

        ok = self.client.post("/api/log/approve", json={"draft": draft["draft"], "gate": draft["gate"], "session_id": "SV-API1"})
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.get_json()["posted"])
        self.assertEqual(ok.get_json()["record"]["session_id"], "SV-API1")

        low = self.service.extract_log(self.sample_img, "image/jpeg", {"sample": "low"})
        dl = self.client.post("/api/log/draft", json={"extraction": low}).get_json()
        blocked = self.client.post("/api/log/approve", json={"draft": dl["draft"], "gate": dl["gate"], "session_id": "SV-API2"})
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.get_json()["error"], "engineer_approval_required")
        approved = self.client.post("/api/log/approve", json={"draft": dl["draft"], "gate": dl["gate"], "session_id": "SV-API2", "engineer_approved": True})
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.get_json()["record"]["lane"], "B")

        conflict = self.service.extract_log(self.sample_img, "image/jpeg", {"sample": "conflict"})
        dc = self.client.post("/api/log/draft", json={"extraction": conflict}).get_json()
        c = self.client.post("/api/log/approve", json={"draft": dc["draft"], "gate": dc["gate"], "session_id": "SV-API3", "engineer_approved": True})
        self.assertEqual(c.status_code, 409)
        self.assertEqual(c.get_json()["error"], "deviation_review_required")

        rows = self.client.get("/api/logs").get_json()["rows"]
        self.assertGreaterEqual(len(rows), 2)
        for r in rows:
            self.assertNotIn("worker", r)
            self.assertNotIn("worker", r.get("cmms_order", {}))

    def test_handover_endpoint(self):
        items = [
            {"id": 1, "severity": 7, "repeat_count": 0, "age_shifts": 3, "text": "Torque"},
            {"id": 2, "severity": 8, "repeat_count": 3, "age_shifts": 4, "text": "AL-412"},
        ]
        resp = self.client.post("/api/handover/brief", json={"items": items})
        self.assertEqual(resp.status_code, 200)
        out = resp.get_json()
        self.assertEqual(out["ranked_ids"][0], 2)
        self.assertEqual(self.client.post("/api/handover/brief", json={"items": []}).status_code, 400)

    def test_unknown_route_is_json(self):
        resp = self.client.get("/api/nope")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()["error"], "not_found")


class RaisingClient(FakeClient):
    def structured(self, *a, **kw):
        raise NebiusError("Nebius Token Factory HTTP 500: upstream error", status=500, code="http_error")


class BudgetClient(FakeClient):
    def structured(self, *a, **kw):
        raise NebiusBudgetExceeded(3.0, 3.0)


class TestLiveApi(unittest.TestCase):
    def _app_with(self, client):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        settings = build_settings(self.tmp.name)
        settings.mode = "live"
        settings.api_key = "test-key"
        svc = Service(settings, client=client)
        return create_app(service=svc, settings=settings).test_client()

    def test_live_ask_with_fake_client(self):
        tc = self._app_with(FakeClient())
        resp = tc.post("/api/ask", json={"question": "Why does step 6 need 42 Nm and not 38?"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["mode"], "live")
        self.assertTrue(data["answered"])
        self.assertEqual(data["model"], "Qwen/Qwen3-30B-A3B-Instruct-2507")

    def test_upstream_error_maps_to_502(self):
        tc = self._app_with(RaisingClient())
        resp = tc.post("/api/ask", json={"question": "What does alarm AL-412 mean?"})
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.get_json()["error"], "http_error")

    def test_budget_exceeded_maps_to_402(self):
        tc = self._app_with(BudgetClient())
        resp = tc.post("/api/ask", json={"question": "What does alarm AL-412 mean?"})
        self.assertEqual(resp.status_code, 402)
        self.assertEqual(resp.get_json()["error"], "budget_exceeded")


if __name__ == "__main__":
    unittest.main(verbosity=2)
