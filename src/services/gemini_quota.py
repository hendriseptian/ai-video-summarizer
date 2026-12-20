"""Daily Gemini usage guard and telemetry using the existing QUOTA_KV binding.

KV is eventually consistent and does not provide atomic increments. These
controls are coarse safeguards and must not be treated as a strict billing cap.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

DEFAULT_DAILY_CALL_LIMIT = 500
DEFAULT_DAILY_TOKEN_LIMIT = 2_000_000
DEFAULT_USAGE_TTL_SECONDS = 60 * 60 * 24 * 3


def _utc_day(now=None):
    value = datetime.fromtimestamp(
        time.time() if now is None else now, tz=timezone.utc
    )
    return value.strftime("%Y%m%d")


def _client_hash(request):
    ip = request.headers.get("CF-Connecting-IP", "").strip()
    if not ip and request.client:
        ip = str(request.client.host or "").strip()
    return hashlib.sha256((ip or "unknown").encode("utf-8")).hexdigest()


async def read_usage(kv, request, now=None):
    key = f"gemini:usage:v1:{_utc_day(now)}:{_client_hash(request)}"
    try:
        raw = await kv.get(key)
        data = json.loads(raw) if raw else {}
        if not isinstance(data, dict):
            data = {}
        return key, {
            "calls": max(int(data.get("calls", 0)), 0),
            "prompt_tokens": max(int(data.get("prompt_tokens", 0)), 0),
            "output_tokens": max(int(data.get("output_tokens", 0)), 0),
            "thinking_tokens": max(int(data.get("thinking_tokens", 0)), 0),
            "total_tokens": max(int(data.get("total_tokens", 0)), 0),
        }
    except Exception:
        return key, None


async def check_daily_quota(
    kv, request, *, call_limit=DEFAULT_DAILY_CALL_LIMIT,
    token_limit=DEFAULT_DAILY_TOKEN_LIMIT, now=None
):
    key, usage = await read_usage(kv, request, now=now)
    if usage is None:
        # Preserve availability when KV is unavailable; monitoring must flag it.
        return True, None, "usage_store_unavailable"
    if usage["calls"] >= call_limit:
        return False, usage, "daily_call_limit"
    if usage["total_tokens"] >= token_limit:
        return False, usage, "daily_token_limit"
    return True, usage, None


async def record_usage(kv, request, usage, now=None):
    key, current = await read_usage(kv, request, now=now)
    if current is None:
        return False
    try:
        delta = {
            "calls": max(int(usage.get("calls", 0) or 0), 0),
            "prompt_tokens": max(int(usage.get("prompt_tokens", 0) or 0), 0),
            "output_tokens": max(int(usage.get("output_tokens", 0) or 0), 0),
            "thinking_tokens": max(int(usage.get("thinking_tokens", 0) or 0), 0),
            "total_tokens": max(int(usage.get("total_tokens", 0) or 0), 0),
        }
        updated = {name: current[name] + delta[name] for name in current}
        await kv.put(
            key, json.dumps(updated, separators=(",", ":")),
            expiration_ttl=DEFAULT_USAGE_TTL_SECONDS
        )
        return True
    except Exception:
        return False
