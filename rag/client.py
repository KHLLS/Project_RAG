"""Kenari chat client for the chef (spec A7, OPEN-1).

One function is the seam: `chat(messages)` returns the assistant text. The
default model is the route `kenari-free`; `KENARI_CHEF_MODEL` overrides it until
OPEN-1 picks a final model. Credentials come from `.env` through
`rag.config.kenari_config`, which strips the inline comment on the base URL.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from . import config as config_module
from .transport import KenariError, post_json

logger = logging.getLogger(__name__)

DEFAULT_MODEL = config_module.DEFAULT_CHEF_MODEL
CHAT_PATH = "chat/completions"

Transport = Callable[..., dict[str, Any]]


class ChatError(KenariError):
    """The chat endpoint answered, but without usable assistant text."""


def chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    config: config_module.KenariConfig | None = None,
    temperature: float = 0.3,
    max_tokens: int = 600,
    transport: Transport | None = None,
) -> str:
    """Send `messages` to Kenari and return the assistant answer as text.

    Raises `KenariError` when the gateway cannot be reached and `ChatError` when
    the response has no assistant text. Neither message contains the API key.
    """
    cfg = config or config_module.kenari_config()
    payload = {
        "model": model or cfg.chef_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    post = transport or post_json
    data = post(cfg.endpoint(CHAT_PATH), payload, api_key=cfg.api_key)

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ChatError(
            "Koki tidak mengirim jawaban yang bisa dibaca. Coba lagi."
        ) from None
    text = (content or "").strip()
    if not text:
        raise ChatError("Koki tidak mengirim jawaban yang bisa dibaca. Coba lagi.")

    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    logger.info(
        "kenari chat model=%s input_tokens=%s output_tokens=%s",
        payload["model"],
        usage.get("input_tokens"),
        usage.get("output_tokens"),
    )
    return text
