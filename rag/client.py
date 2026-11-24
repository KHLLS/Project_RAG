"""Kenari chat client for the chef (spec A7, OPEN-1).

One function is the seam: `chat(messages)` returns the assistant text. The
default model is `deepseek-v4-1-flash`, chosen by the owner on 24 Nov ("pake
deepseek gausah laguna") after a probe answered a Chef Rumahan prompt with two
recipe contexts inside the 600-token budget (`finish_reason: stop`, 309 chars).
The route `kenari-free` rotates models and can answer with `content: null`, so
it is not the default. The `KENARI_CHEF_MODEL` override stays the single escape
hatch (spec A7, OPEN-1). Credentials come from `.env` through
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

# One user-facing message for both unusable-response paths, in the persona's
# professional register.
_NO_ANSWER = "Saya belum menerima jawaban yang bisa dibaca. Coba lagi."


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
        raise ChatError(_NO_ANSWER) from None
    text = (content or "").strip()
    if not text:
        raise ChatError(_NO_ANSWER)

    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    logger.info(
        "kenari chat model=%s input_tokens=%s output_tokens=%s",
        payload["model"],
        usage.get("input_tokens"),
        usage.get("output_tokens"),
    )
    return text
