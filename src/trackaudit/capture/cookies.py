"""Snapshot de cookies al final de cada paso."""
from __future__ import annotations

from typing import Any

from playwright.async_api import BrowserContext


async def snapshot_cookies(context: BrowserContext) -> list[dict[str, Any]]:
    try:
        cookies = await context.cookies()
    except Exception:
        return []
    return [
        {k: c.get(k) for k in ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")}
        for c in cookies
    ]
