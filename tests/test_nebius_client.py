"""Client-level tests with a fake HTTP transport (no network, no API key)."""
from __future__ import annotations

import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.nebius_client import (  # noqa: E402
    NebiusBudgetExceeded,
    NebiusClient,
    NebiusError,
    estimate_cost_usd,
    extract_json,
)


def chat_body(content, model="Qwen/Qwen3-30B-A3B-Instruct-2507", usage=None):
    return json.dumps(
        {
            "id": "cmpl-test",
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content},
                }
            ],
            "usage": usage or {"prompt_tokens": 120, "completion_tokens": 30},
        }
    ).encode("utf-8")


class Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body, "timeout": timeout})
        item = self.responses.pop(0) if self.responses else (500, {}, b'{"error":{"message":"no reply queued"}}')
        if callable(item):
            return item
        return item


class TestExtractJson(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_fenced(self):
        s = '```json\n{"answered": true, "citations": [1]}\n```'
        self.assertEqual(extract_json(s), {"answered": True, "citations": [1]})

    def test_prose_around_object(self):
        s = 'Here is the JSON:\n{"x": "a } brace in string", "y": [1,2]}\nDone.'
        self.assertEqual(extract_json(s), {"x": "a } brace in string", "y": [1, 2]})

    def test_invalid(self):
        self.assertIsNone(extract_json("no json here"))
        self.assertIsNone(extract_json(""))


class TestCost(unittest.TestCase):
    def test_nemotron_vl(self):
        cost = estimate_cost_usd(
            "nvidia/Nemotron-3.5-Super-VL",
            {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000},
        )
        self.assertAlmostEqual(cost, 0.30 + 0.90, places=6)

    def test_cached_tokens(self):
        cost = estimate_cost_usd(
            "nvidia/Nemotron-3.5-Super-VL",
            {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000, "prompt_tokens_details": {"cached_tokens": 500_000}},
        )
        self.assertAlmostEqual(cost, 0.5 * 0.30 + 0.5 * 0.06 + 0.90, places=6)

    def test_unknown_model_is_zero(self):
        self.assertEqual(estimate_cost_usd("unknown/model", {"prompt_tokens": 1000, "completion_tokens": 1000}), 0.0)


class TestClientRequests(unittest.TestCase):
    def test_direct_endpoint_path_headers_model(self):
        rec = Recorder([(200, {}, chat_body('{"answered": true}'))])
        c = NebiusClient("sk-test", opener=rec, sleep=lambda s: None)
        out = c.structured(
            "Qwen/Qwen3-30B-A3B-Instruct-2507",
            [{"role": "user", "content": "hi"}],
            {"type": "object", "properties": {"answered": {"type": "boolean"}}},
            schema_name="grounded_answer",
        )
        self.assertEqual(len(rec.calls), 1)
        call = rec.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], "https://api.tokenfactory.nebius.com/v1/chat/completions")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sk-test")
        payload = json.loads(call["body"].decode("utf-8"))
        self.assertEqual(payload["model"], "Qwen/Qwen3-30B-A3B-Instruct-2507")
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertEqual(payload["response_format"]["json_schema"]["name"], "grounded_answer")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertEqual(out["parsed"], {"answered": True})
        self.assertEqual(out["format_used"], "json_schema")
        self.assertGreater(out["cost_usd"], 0)

    def test_schema_fallback_on_400(self):
        rec = Recorder(
            [
                (400, {}, b'{"error":{"message":"response_format json_schema not supported"}}'),
                (200, {}, chat_body('{"ok": true}')),
            ]
        )
        c = NebiusClient("k", opener=rec, sleep=lambda s: None)
        out = c.structured("nvidia/Nemotron-3_5-Lightning", [{"role": "user", "content": "x"}], {"type": "object"})
        self.assertEqual(len(rec.calls), 2)
        second = json.loads(rec.calls[1]["body"].decode("utf-8"))
        self.assertEqual(second["response_format"], {"type": "json_object"})
        self.assertEqual(out["format_used"], "json_object")
        self.assertEqual(out["parsed"], {"ok": True})

    def test_retry_on_503_then_success(self):
        sleeps = []
        rec = Recorder([(503, {}, b"busy"), (200, {}, chat_body('{"ok": 1}'))])
        c = NebiusClient("k", opener=rec, sleep=sleeps.append)
        out = c.chat("Qwen/Qwen3-30B-A3B-Instruct-2507", [{"role": "user", "content": "x"}])
        self.assertEqual(len(rec.calls), 2)
        self.assertEqual(len(sleeps), 1)
        self.assertEqual(out["content"], '{"ok": 1}')

    def test_401_is_not_retried(self):
        rec = Recorder([(401, {}, b'{"error":{"message":"invalid api key"}}')])
        c = NebiusClient("bad", opener=rec, sleep=lambda s: None)
        with self.assertRaises(NebiusError) as ctx:
            c.chat("Qwen/Qwen3-30B-A3B-Instruct-2507", [{"role": "user", "content": "x"}])
        self.assertEqual(ctx.exception.status, 401)
        self.assertEqual(len(rec.calls), 1)

    def test_budget_cap(self):
        rec = Recorder([(200, {}, chat_body('{"ok": 1}', usage={"prompt_tokens": 100000, "completion_tokens": 100000}))])
        c = NebiusClient("k", opener=rec, budget_cap_usd=0.0001, sleep=lambda s: None)
        c.structured("nvidia/Nemotron-3.5-Super-VL", [{"role": "user", "content": "x"}], {"type": "object"})
        with self.assertRaises(NebiusBudgetExceeded):
            c.chat("nvidia/Nemotron-3.5-Super-VL", [{"role": "user", "content": "y"}])
        self.assertEqual(len(rec.calls), 1)

    def test_vision_sends_data_uri(self):
        rec = Recorder([(200, {}, chat_body('{"document_type":"handwritten_log"}', model="nvidia/Nemotron-3.5-Super-VL"))])
        c = NebiusClient("k", opener=rec, sleep=lambda s: None)
        img = b"\xff\xd8\xff\xe0fakejpegbytes"
        out = c.vision(
            "nvidia/Nemotron-3.5-Super-VL",
            system_prompt="sys",
            user_prompt="read it",
            schema={"type": "object"},
            schema_name="field_lens_extraction",
            image_bytes=img,
            mime="image/jpeg",
        )
        payload = json.loads(rec.calls[0]["body"].decode("utf-8"))
        self.assertEqual(payload["model"], "nvidia/Nemotron-3.5-Super-VL")
        user = payload["messages"][1]["content"]
        self.assertEqual(user[0]["type"], "text")
        self.assertEqual(user[1]["type"], "image_url")
        url = user[1]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), img)
        self.assertEqual(out["parsed"]["document_type"], "handwritten_log")

    def test_usage_ledger_file(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "usage.json")
            rec = Recorder([(200, {}, chat_body('{"ok":1}'))])
            c = NebiusClient("k", opener=rec, usage_path=path, sleep=lambda s: None, budget_cap_usd=3.0)
            c.structured("Qwen/Qwen3-30B-A3B-Instruct-2507", [{"role": "user", "content": "x"}], {"type": "object"})
            c2 = NebiusClient("k", opener=Recorder([]), usage_path=path, sleep=lambda s: None, budget_cap_usd=3.0)
            self.assertAlmostEqual(c2.spend_usd, c.spend_usd, places=8)
            self.assertGreater(c2.spend_usd, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
