import unittest

from src.services.request_guard import check_request_limit


class FakeRequest:
    def __init__(self, ip="203.0.113.10"):
        self.headers = {"CF-Connecting-IP": ip}
        self.client = None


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


class RequestGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_allows_requests_below_limit(self):
        kv = FakeKV()
        allowed, remaining, reset = await check_request_limit(
            kv, FakeRequest(), limit=2, window_seconds=60, now=120
        )
        self.assertTrue(allowed)
        self.assertEqual(remaining, 1)
        self.assertEqual(reset, 180)

    async def test_blocks_when_fixed_window_limit_is_reached(self):
        kv = FakeKV()
        request = FakeRequest()
        first = await check_request_limit(
            kv, request, limit=1, window_seconds=60, now=120
        )
        second = await check_request_limit(
            kv, request, limit=1, window_seconds=60, now=121
        )
        self.assertTrue(first[0])
        self.assertFalse(second[0])
        self.assertEqual(second[1], 0)
        self.assertEqual(second[2], 180)

    async def test_different_clients_have_separate_counters(self):
        kv = FakeKV()
        first = await check_request_limit(
            kv, FakeRequest("203.0.113.10"), limit=1, now=120
        )
        second = await check_request_limit(
            kv, FakeRequest("203.0.113.11"), limit=1, now=120
        )
        self.assertTrue(first[0])
        self.assertTrue(second[0])

    async def test_kv_failure_fails_open_without_breaking_endpoint(self):
        allowed, remaining, reset = await check_request_limit(
            FakeKV(fail=True), FakeRequest(), limit=1, now=120
        )
        self.assertTrue(allowed)
        self.assertIsNone(remaining)
        self.assertEqual(reset, 180)


if __name__ == "__main__":
    unittest.main()
