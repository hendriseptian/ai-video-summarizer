"""Durable Object-backed per-client request limiter.

Each client hash is routed to one Durable Object instance. SQLite performs the
counter update inside the object, avoiding KV read-modify-write races.
"""
import hashlib
import json
import time
from datetime import datetime, timezone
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



def _daily_key(now=None):
    current = datetime.fromtimestamp(time.time() if now is None else now, tz=timezone.utc)
    return current.strftime("%Y%m%d")


async def check_durable_daily_quota(namespace, request, *, request_limit=100, token_limit=2_000_000, now=None):
    day = _daily_key(now)
    key = _client_key(request)
    stub = namespace.get(namespace.idFromName(key))
    url = f"https://request-limiter/quota/check?day={day}&request_limit={int(request_limit)}&token_limit={int(token_limit)}"
    response = await stub.fetch(url)
    payload = json.loads(await response.text())
    return bool(payload["allowed"]), payload.get("usage"), payload.get("reason")


async def record_durable_gemini_usage(namespace, request, usage, now=None):
    day = _daily_key(now)
    key = _client_key(request)
    fields = ("calls", "prompt_tokens", "output_tokens", "thinking_tokens", "total_tokens")
    values = {name: max(int(usage.get(name, 0) or 0), 0) for name in fields}
    query = "&".join(f"{name}={values[name]}" for name in fields)
    stub = namespace.get(namespace.idFromName(key))
    response = await stub.fetch(f"https://request-limiter/quota/record?day={day}&{query}")
    payload = json.loads(await response.text())
    return bool(payload.get("ok"))


class RequestRateLimiter(DurableObject):
    """One serialized, persistent counter per client identity."""

    def __init__(self, ctx, env):
        self.ctx = ctx
        self.env = env

        self.ctx.storage.sql.exec(
            """CREATE TABLE IF NOT EXISTS daily_usage (
                day TEXT PRIMARY KEY,
                requests INTEGER NOT NULL DEFAULT 0,
                calls INTEGER NOT NULL DEFAULT 0,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                thinking_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0
            )"""
        )
        self.ctx.storage.sql.exec(
            """CREATE TABLE IF NOT EXISTS request_windows (
                window_start INTEGER PRIMARY KEY,
                count INTEGER NOT NULL
            )"""
        )

    def fetch(self, request):
        params = parse_qs(urlsplit(request.url).query)
        path = urlsplit(request.url).path
        if path == "/quota/check":
            day = params["day"][0]
            request_limit = int(params["request_limit"][0])
            token_limit = int(params["token_limit"][0])
            cursor = self.ctx.storage.sql.exec(
                """INSERT INTO daily_usage (day, requests) VALUES (?, 1)
                   ON CONFLICT(day) DO UPDATE SET requests = daily_usage.requests + 1
                   WHERE daily_usage.requests < ? AND daily_usage.total_tokens < ?
                   RETURNING requests, calls, prompt_tokens, output_tokens, thinking_tokens, total_tokens""",
                day, request_limit, token_limit,
            )
            try:
                row = cursor.one()
                allowed = True
            except Exception:
                row = self.ctx.storage.sql.exec(
                    "SELECT requests, calls, prompt_tokens, output_tokens, thinking_tokens, total_tokens FROM daily_usage WHERE day = ?",
                    day,
                ).one()
                allowed = False
            usage = {name: int(getattr(row, name)) for name in ("requests", "calls", "prompt_tokens", "output_tokens", "thinking_tokens", "total_tokens")}
            reason = None if allowed else ("daily_request_limit" if usage["requests"] >= request_limit else "daily_token_limit")
            return Response(json.dumps({"allowed": allowed, "usage": usage, "reason": reason}), headers={"Content-Type": "application/json"})
        if path == "/quota/record":
            day = params["day"][0]
            names = ("calls", "prompt_tokens", "output_tokens", "thinking_tokens", "total_tokens")
            values = {name: max(int(params.get(name, ["0"])[0]), 0) for name in names}
            self.ctx.storage.sql.exec(
                """INSERT INTO daily_usage (day, calls, prompt_tokens, output_tokens, thinking_tokens, total_tokens)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(day) DO UPDATE SET
                   calls = daily_usage.calls + excluded.calls,
                   prompt_tokens = daily_usage.prompt_tokens + excluded.prompt_tokens,
                   output_tokens = daily_usage.output_tokens + excluded.output_tokens,
                   thinking_tokens = daily_usage.thinking_tokens + excluded.thinking_tokens,
                   total_tokens = daily_usage.total_tokens + excluded.total_tokens""",
                day, values["calls"], values["prompt_tokens"], values["output_tokens"], values["thinking_tokens"], values["total_tokens"],
            )
            return Response('{"ok":true}', headers={"Content-Type": "application/json"})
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
