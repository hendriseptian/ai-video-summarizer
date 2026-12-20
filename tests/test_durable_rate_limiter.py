import json
import unittest
from urllib.parse import urlsplit, parse_qs

from src.services.durable_rate_limiter import check_durable_request_limit


class FakeResponse:
    async def text(self):
        return json.dumps({
            "allowed": True,
            "remaining": 29,
            "reset": 180,
        })


class FakeStub:
    def __init__(self):
        self.url = None

    async def fetch(self, url):
        self.url = url
        return FakeResponse()


class FakeNamespace:
    def __init__(self):
        self.key = None
        self.stub = FakeStub()

    def idFromName(self, key):
        self.key = key
        return "fake-id"

    def get(self, object_id):
        assert object_id == "fake-id"
        return self.stub


class FakeRequest:
    def __init__(self, ip="203.0.113.40"):
        self.headers = {"CF-Connecting-IP": ip}
        self.client = None


class DurableRateLimiterClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_routes_client_to_durable_object_and_returns_quota(self):
        namespace = FakeNamespace()
        allowed, remaining, reset = await check_durable_request_limit(
            namespace, FakeRequest(), limit=30, window_seconds=60, now=120
        )
        self.assertTrue(allowed)
        self.assertEqual(remaining, 29)
        self.assertEqual(reset, 180)
        self.assertIsNotNone(namespace.key)
        params = parse_qs(urlsplit(namespace.stub.url).query)
        self.assertEqual(params["window"], ["120"])
        self.assertEqual(params["limit"], ["30"])
        self.assertEqual(params["reset"], ["180"])

    async def test_different_clients_get_different_durable_objects(self):
        first = FakeNamespace()
        second = FakeNamespace()
        await check_durable_request_limit(first, FakeRequest("203.0.113.40"), now=120)
        await check_durable_request_limit(second, FakeRequest("203.0.113.41"), now=120)
        self.assertNotEqual(first.key, second.key)


if __name__ == "__main__":
    unittest.main()
