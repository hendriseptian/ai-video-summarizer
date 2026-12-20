import json
import unittest

from src.services.gemini_quota import check_daily_quota, read_usage, record_usage


class FakeRequest:
    headers = {"CF-Connecting-IP": "203.0.113.20"}
    client = None


class FakeKV:
    def __init__(self, fail=False):
        self.values = {}
        self.fail = fail

    async def get(self, key):
        if self.fail:
            raise RuntimeError("KV unavailable")
        return self.values.get(key)

    async def put(self, key, value, expiration_ttl=None):
        if self.fail:
            raise RuntimeError("KV unavailable")
        self.values[key] = value


class GeminiQuotaTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_usage_allows_request(self):
        allowed, usage, reason = await check_daily_quota(
            FakeKV(), FakeRequest(), call_limit=2, now=1_800_000_000
        )
        self.assertTrue(allowed)
        self.assertEqual(usage["calls"], 0)
        self.assertIsNone(reason)

    async def test_daily_call_limit_blocks(self):
        kv = FakeKV()
        await record_usage(kv, FakeRequest(), {"calls": 2}, now=1_800_000_000)
        allowed, usage, reason = await check_daily_quota(
            kv, FakeRequest(), call_limit=2, now=1_800_000_000
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "daily_call_limit")

    async def test_daily_token_limit_blocks(self):
        kv = FakeKV()
        await record_usage(
            kv, FakeRequest(), {"calls": 1, "total_tokens": 100},
            now=1_800_000_000
        )
        allowed, usage, reason = await check_daily_quota(
            kv, FakeRequest(), token_limit=100, now=1_800_000_000
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "daily_token_limit")

    async def test_usage_is_accumulated(self):
        kv = FakeKV()
        await record_usage(
            kv, FakeRequest(),
            {"calls": 1, "prompt_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            now=1_800_000_000
        )
        await record_usage(
            kv, FakeRequest(),
            {"calls": 1, "prompt_tokens": 20, "output_tokens": 5, "total_tokens": 25},
            now=1_800_000_000
        )
        _, usage = await read_usage(kv, FakeRequest(), now=1_800_000_000)
        self.assertEqual(usage["calls"], 2)
        self.assertEqual(usage["total_tokens"], 40)

    async def test_thinking_tokens_are_persisted(self):
        kv = FakeKV()
        await record_usage(
            kv, FakeRequest(),
            {"calls": 1, "thinking_tokens": 7, "total_tokens": 7},
            now=1_800_000_000
        )
        _, usage = await read_usage(kv, FakeRequest(), now=1_800_000_000)
        self.assertEqual(usage["thinking_tokens"], 7)

    async def test_invalid_usage_metadata_does_not_raise(self):
        result = await record_usage(
            FakeKV(), FakeRequest(),
            {"calls": "not-a-number", "total_tokens": None},
            now=1_800_000_000
        )
        self.assertFalse(result)

    async def test_kv_failure_does_not_take_application_offline(self):
        allowed, usage, reason = await check_daily_quota(
            FakeKV(fail=True), FakeRequest(), now=1_800_000_000
        )
        self.assertTrue(allowed)
        self.assertIsNone(usage)
        self.assertEqual(reason, "usage_store_unavailable")


if __name__ == "__main__":
    unittest.main()
