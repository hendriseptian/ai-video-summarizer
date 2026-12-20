"""Durable Object-backed per-client request limiter.

Each client hash is routed to one Durable Object instance. SQLite performs the
counter update inside the object, avoiding KV read-modify-write races.
"""
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

try:
    from workers import DurableObject, Response
except ImportError:  # Local unit tests run outside the Cloudflare Workers runtime.
    class DurableObject:
        def __init__(self, ctx, env):
            self.ctx = ctx
            self.env = env

    class Response:
        def __init__(self, body, headers=None):
            self.body = body
            self.headers = headers or {}


def _client_key(request):
    ip = request.headers.get("CF-Connecting-IP", "").strip()
    if not ip and request.client:
        ip = str(request.client.host or "").strip()
    return hashlib.sha256((ip or "unknown").encode("utf-8")).hexdigest()


async def check_durable_request_limit(
    namespace, request, *, limit=30, window_seconds=60, now=None
):
    """Check and atomically increment one client's counter.

    Returns (allowed, remaining, reset_epoch). Exceptions are intentionally
    left to the caller, which can apply its documented fail-open fallback.
    """
    current = int(time.time() if now is None else now)
    window_start = (current // window_seconds) * window_seconds
    reset = window_start + window_seconds
    key = _client_key(request)
    object_id = namespace.idFromName(key)
    stub = namespace.get(object_id)
    url = (
        "https://request-limiter/check"
        f"?window={window_start}&limit={int(limit)}"
        f"&reset={reset}"
    )
    response = await stub.fetch(url)
    payload = json.loads(await response.text())
    return bool(payload["allowed"]), payload.get("remaining"), int(payload["reset"])


class RequestRateLimiter(DurableObject):
    """One serialized, persistent counter per client identity."""

    def __init__(self, ctx, env):
        self.ctx = ctx
        self.env = env
        self.ctx.storage.sql.exec(
            """CREATE TABLE IF NOT EXISTS request_windows (
                window_start INTEGER PRIMARY KEY,
                count INTEGER NOT NULL
            )"""
        )

    def fetch(self, request):
        params = parse_qs(urlsplit(request.url).query)
        window_start = int(params["window"][0])
        limit = int(params["limit"][0])
        reset = int(params["reset"][0])

        # One SQL statement atomically increments only while below the limit.
        cursor = self.ctx.storage.sql.exec(
            """INSERT INTO request_windows (window_start, count)
               VALUES (?, 1)
               ON CONFLICT(window_start) DO UPDATE
               SET count = request_windows.count + 1
               WHERE request_windows.count < ?
               RETURNING count""",
            window_start,
            limit,
        )
        try:
            row = cursor.one()
            count = int(row.count)
            allowed = True
        except Exception:
            row = self.ctx.storage.sql.exec(
                "SELECT count FROM request_windows WHERE window_start = ?",
                window_start,
            ).one()
            count = int(row.count)
            allowed = False

        # Keep only the active window and a small diagnostic buffer.
        self.ctx.storage.sql.exec(
            "DELETE FROM request_windows WHERE window_start < ?",
            window_start - 2 * 60,
        )
        body = json.dumps({
            "allowed": allowed,
            "remaining": max(limit - count, 0),
            "reset": reset,
        })
        return Response(body, headers={"Content-Type": "application/json"})
