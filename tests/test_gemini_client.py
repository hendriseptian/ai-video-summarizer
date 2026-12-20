import unittest
from unittest.mock import AsyncMock, patch

from src.services import gemini_client


class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeAsyncClient:
    queue = []
    calls = []

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class GeminiClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FakeAsyncClient.queue = []
        FakeAsyncClient.calls = []

    async def test_missing_api_key_fails_without_network_call(self):
        with self.assertRaises(gemini_client.GeminiAPIError) as caught:
            await gemini_client.generate_content(
                "", "gemini-3.8-flash", "system", "prompt"
            )
        self.assertIn("GEMINI_API_KEY", str(caught.exception))
        self.assertEqual(FakeAsyncClient.calls, [])

    async def test_success_uses_gemini_generate_content_contract(self):
        expected = {
            "candidates": [{
                "content": {"parts": [{"text": '{"ok": true}'}]}
            }],
            "usageMetadata": {
                "promptTokenCount": 12,
                "candidatesTokenCount": 4,
                "totalTokenCount": 16
            }
        }
        FakeAsyncClient.queue = [FakeResponse(200, expected)]

        with patch.object(gemini_client.httpx, "AsyncClient", FakeAsyncClient):
            result = await gemini_client.generate_content(
                "test-secret", "gemini-3.8-flash", "system prompt",
                "user prompt", max_output_tokens=321
            )

        self.assertEqual(result, expected)
        url, request = FakeAsyncClient.calls[0]
        self.assertTrue(url.endswith("/gemini-3.8-flash:generateContent"))
        self.assertEqual(request["headers"]["x-goog-api-key"], "test-secret")
        self.assertEqual(
            request["json"]["generationConfig"]["responseMimeType"],
            "application/json"
        )
        self.assertEqual(
            request["json"]["generationConfig"]["maxOutputTokens"],
            321
        )

    async def test_retries_rate_limit_then_succeeds(self):
        expected = {
            "candidates": [{
                "content": {"parts": [{"text": '{"ok": true}'}]}
            }]
        }
        FakeAsyncClient.queue = [
            FakeResponse(429, {"error": {"message": "private provider detail"}}, {"Retry-After": "0"}),
            FakeResponse(200, expected)
        ]

        with patch.object(gemini_client.httpx, "AsyncClient", FakeAsyncClient), \
             patch.object(gemini_client.asyncio, "sleep", new=AsyncMock()):
            result = await gemini_client.generate_content(
                "test-secret", "gemini-3.8-flash", "system", "prompt"
            )

        self.assertEqual(result, expected)
        self.assertEqual(len(FakeAsyncClient.calls), 2)

    async def test_auth_error_is_not_retried_or_leaked(self):
        FakeAsyncClient.queue = [
            FakeResponse(403, {"error": {"message": "sensitive provider detail"}})
        ]

        with patch.object(gemini_client.httpx, "AsyncClient", FakeAsyncClient):
            with self.assertRaises(gemini_client.GeminiAPIError) as caught:
                await gemini_client.generate_content(
                    "test-secret", "gemini-3.8-flash", "system", "prompt"
                )

        self.assertEqual(len(FakeAsyncClient.calls), 1)
        self.assertIn("authentication or permission", str(caught.exception))
        self.assertNotIn("sensitive provider detail", str(caught.exception))

    async def test_empty_candidate_is_rejected(self):
        FakeAsyncClient.queue = [FakeResponse(200, {"candidates": []})]

        with patch.object(gemini_client.httpx, "AsyncClient", FakeAsyncClient):
            with self.assertRaises(gemini_client.GeminiAPIError) as caught:
                await gemini_client.generate_content(
                    "test-secret", "gemini-3.8-flash", "system", "prompt"
                )

        self.assertIn("no analysis candidate", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
