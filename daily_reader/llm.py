"""Thin DeepSeek client (OpenAI-compatible). Returns parsed JSON dicts.

Keeps prompt construction out of here; callers pass system+user messages.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from openai import OpenAI

from . import config

log = logging.getLogger(__name__)

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=config.load_api_key(),
            base_url=config.DEEPSEEK_BASE_URL,
        )
    return _client


def chat_json(system: str, user: str, *, temperature: float = 0.3) -> dict[str, Any]:
    """Call the model and return parsed JSON. Raises on transport or parse failure.

    The caller is responsible for validating the dict against a pydantic model.
    """
    client = _get_client()
    resp = client.chat.completions.create(
        model=config.DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=temperature,
        response_format={"type": "json_object"},
    )
    content = resp.choices[0].message.content or ""
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        snippet = content[:200].replace("\n", " ")
        raise ValueError(f"Model returned non-JSON output: {snippet!r}") from exc
