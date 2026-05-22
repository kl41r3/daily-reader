"""Small HTTP helpers with sane defaults, retries, and polite headers.

The project venv is Python 3.12, so httpx's TLS is reliable here (the 3.14 stdlib
SSL quirk does not apply). A single shared client keeps connections warm.
"""

from __future__ import annotations

import logging
import time

import httpx

from .config import CURATION

log = logging.getLogger(__name__)

_client: httpx.Client | None = None


def _client_once() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            headers={"User-Agent": CURATION.user_agent},
            timeout=CURATION.http_timeout_s,
            follow_redirects=True,
        )
    return _client


def _get(url: str, *, retries: int = 3, backoff: float = 1.5) -> httpx.Response:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = _client_once().get(url)
            resp.raise_for_status()
            return resp
        except (httpx.HTTPError,) as exc:  # network or 4xx/5xx
            last = exc
            wait = backoff ** attempt
            log.warning("GET %s failed (attempt %d/%d): %s", url, attempt + 1, retries, exc)
            time.sleep(wait)
    assert last is not None
    raise last


def get_text(url: str) -> str:
    resp = _get(url)
    resp.encoding = resp.encoding or "utf-8"
    return resp.text


def get_json(url: str) -> dict:
    return _get(url).json()
