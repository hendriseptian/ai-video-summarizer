import json
import unittest
from urllib.parse import parse_qs, urlsplit

from src.services.durable_rate_limiter import (
    check_durable_daily_quota,
    record_durable_gemini_usage,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    async def text(self):
        return json.dumps(self.payload)


class FakeStub:
    def __init__(self):
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        path = urlsplit(url).path
        if path == "/quota/check":
            return FakeResponse({
                "allowed": True,
                "usage": {"requests": 1, "total_tokens": 0},
                "reason": None,
            })
        return FakeResponse({"ok": True})


class FakeNamespace:
    def __init__(self):
        self.stub = FakeStub()
        self.names = []

    def idFromName(self, name):
        self.names.append(name)
        return name

    def get(self, object_id):
        return self.stub


class FakeRequest:
    headers = {"CF-Connecting-IP": "203.0.113.44"}
    client = None


class DurableGeminiQuotaTests(unittest.IsolatedAsyncioTestCase):
    async def test_daily_quota_uses_stable_client_object_and_utc_day(self):
        namespace = FakeNamespace()
        allowed, usage, reason = await check_durable_daily_quota(
            namespace, FakeRequest(), request_limit=100,
            token_limit=2_000_000, now=1_800_000_000,
        )
        self.assertTrue(allowed)
        self.assertEqual(usage["requests"], 1)
        self.assertIsNone(reason)
        self.assertEqual(len(namespace.names), 1)
        query = parse_qs(urlsplit(namespace.stub.calls[0]).query)
        self.assertEqual(query["day"], ["20270115"])
        self.assertEqual(query["request_limit"], ["100"])

    async def test_usage_recording_sends_all_token_dimensions(self):
        namespace = FakeNamespace()
        ok = await record_durable_gemini_usage(
            namespace, FakeRequest(),
            {
                "calls": 3,
                "prompt_tokens": 120,
                "output_tokens": 80,
                "thinking_tokens": 20,
                "total_tokens": 220,
            },
            now=1_800_000_000,
        )
        self.assertTrue(ok)
        query = parse_qs(urlsplit(namespace.stub.calls[0]).query)
        self.assertEqual(query["calls"], ["3"])
        self.assertEqual(query["prompt_tokens"], ["120"])
        self.assertEqual(query["output_tokens"], ["80"])
        self.assertEqual(query["thinking_tokens"], ["20"])
        self.assertEqual(query["total_tokens"], ["220"])


if __name__ == "__main__":
    unittest.main()
