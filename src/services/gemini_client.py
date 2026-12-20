"""Gemini Developer API client for Cloudflare Python Workers.

The API key is supplied by the caller from a Worker secret. This module
never logs request prompts, transcript content, or credentials.
"""

import asyncio
import json
import httpx2 as httpx


GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_RETRIES = 2
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GeminiAPIError(RuntimeError):
    """Sanitized provider error safe to pass through application handling."""

    def __init__(self, message, status_code=None, retryable=False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def _retry_delay(response, attempt):
    """Bounded exponential backoff, honoring a numeric Retry-After if present."""
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("Retry-After")
    if retry_after:
        try:
            return min(max(float(retry_after), 0.0), 8.0)
        except (TypeError, ValueError):
            pass
    return min(1.0 * (2 ** attempt), 8.0)


def _safe_provider_message(status_code):
    if status_code in (401, 403):
        return "Gemini authentication or permission failed. Verify the GEMINI_API_KEY secret and API access."
    if status_code == 404:
        return "The configured Gemini model was not found or is unavailable to this project."
    if status_code == 429:
        return "Gemini rate limit or quota was reached. Try again later or review the Google AI Studio limits."
    if status_code == 400:
        return "Gemini rejected the generation request. Check the model and request configuration."
    if status_code >= 500:
        return "Gemini is temporarily unavailable. Please try again later."
    return "Gemini request failed. Please try again later."


async def generate_content(
    api_key,
    model,
    system_prompt,
    user_prompt,
    max_output_tokens=5000,
    timeout=DEFAULT_TIMEOUT_SECONDS,
    max_retries=DEFAULT_MAX_RETRIES,
):
    """Call Gemini generateContent with bounded retry for transient failures."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise GeminiAPIError(
            "Gemini API key is not configured. Add GEMINI_API_KEY as a Cloudflare Worker secret."
        )

    if not isinstance(model, str) or not model.strip():
        raise GeminiAPIError("Gemini model is not configured.")

    url = f"{GEMINI_API_BASE_URL}/{model.strip()}:generateContent"
    payload = {
        "systemInstruction": {
            "parts": [{"text": str(system_prompt)}]
        },
        "contents": [{
            "role": "user",
            "parts": [{"text": str(user_prompt)}]
        }],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": int(max_output_tokens),
            "responseMimeType": "application/json"
        }
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key.strip()
    }

    last_network_error = None

    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    url,
                    headers=headers,
                    json=payload
                )

            if response.status_code == 200:
                try:
                    data = response.json()
                except Exception:
                    raise GeminiAPIError(
                        "Gemini returned an invalid JSON response.",
                        status_code=502
                    )

                if not isinstance(data, dict):
                    raise GeminiAPIError(
                        "Gemini returned an unexpected response format.",
                        status_code=502
                    )

                candidates = data.get("candidates")
                if not isinstance(candidates, list) or not candidates:
                    raise GeminiAPIError(
                        "Gemini returned no analysis candidate.",
                        status_code=502
                    )

                return data

            retryable = response.status_code in RETRYABLE_STATUS_CODES
            if retryable and attempt < max_retries:
                await asyncio.sleep(_retry_delay(response, attempt))
                continue

            raise GeminiAPIError(
                _safe_provider_message(response.status_code),
                status_code=response.status_code,
                retryable=retryable
            )

        except GeminiAPIError:
            raise
        except Exception:
            # Do not expose provider/network exception text; it can contain
            # request details and is not useful to the public API consumer.
            last_network_error = True
            if attempt < max_retries:
                await asyncio.sleep(min(1.0 * (2 ** attempt), 8.0))
                continue

    if last_network_error:
        raise GeminiAPIError(
            "Could not connect to Gemini after the allowed retries.",
            status_code=502,
            retryable=True
        )

    raise GeminiAPIError("Gemini request failed.", status_code=502)
