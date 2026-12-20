"""Best-effort request protection backed by the configured Cloudflare KV binding.

KV counters are eventually consistent and non-atomic. This guard is a coarse
abuse-reduction layer, not a strict billing or concurrency-safe quota system.
"""
import hashlib
import time

DEFAULT_LIMIT = 30
DEFAULT_WINDOW_SECONDS = 60
DEFAULT_TTL_SECONDS = 120


def client_identifier(request):
    """Prefer Cloudflare's client IP header; fall back to ASGI client host."""
    value = request.headers.get("CF-Connecting-IP", "").strip()
    if not value and request.client:
        value = str(request.client.host or "").strip()
    if not value:
        value = "unknown"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def check_request_limit(
    kv,
    request,
    *,
    limit=DEFAULT_LIMIT,
    window_seconds=DEFAULT_WINDOW_SECONDS,
    now=None,
):
    """Return (allowed, remaining, reset_epoch); fail open on KV errors.

    Fixed-window increments can race under concurrent requests because KV
    does not provide atomic increment. Use Cloudflare Rate Limiting or a
    Durable Object for strict enforcement.
    """
    current = int(time.time() if now is None else now)
    window = current // window_seconds
    reset = (window + 1) * window_seconds
    key = f"rl:v1:{window}:{client_identifier(request)}"

    try:
        raw = await kv.get(key)
        count = int(raw or 0)
        if count >= limit:
            return False, 0, reset
        await kv.put(
            key,
            str(count + 1),
            expiration_ttl=DEFAULT_TTL_SECONDS,
        )
        return True, max(limit - count - 1, 0), reset
    except Exception:
        # Do not take existing application workflows offline if KV is
        # temporarily unavailable. This condition should be monitored.
        return True, None, reset
