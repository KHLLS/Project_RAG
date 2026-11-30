"""OpenCode Go chat client for the chef (ADR 0003).

One function is the seam: `chat(messages)` returns the assistant text. The chef
model is `deepseek-v4.1-flash` on `https://opencode.ai/zen/go/v1`, reached with
the owner's OpenCode Go key (`OPENCODE_API_KEY`). `jev-1.14` on that host is a
`decision` model, so it cannot serve this endpoint; the System One guardrail
calls the same gateway through `/systemone` (ADR 0004).

This model spends `max_tokens` on a reasoning pass before writing any answer:
the 25 Nov 2026 Kenari probe of `resep rendang` used all 600 tokens on reasoning
(`finish_reason: length`, empty text) and a successful run spent 3.372
completion tokens, so the budget stays 4096. `reasoning_effort` defaults to
`"none"`: with the default effort the same prompt wrote ~2.200 characters of
reasoning before any text (first text at 13-20 s), while `"none"` produced no
reasoning, first text at 4,5 s, and a 6,3 s total. The OpenCode Go probe of the
same prompt only recorded answer text of 679-858 characters; the completion-token
figure is Kenari's, not Go's. The gateway rejects a request without a plausible
`User-Agent` (403) and without `x-opencode-session` (400), which `chat` always
sends. Credentials come from `.env` through `rag.config.chef_config`, which
strips the inline comment on the base URL. Neither the key nor the session id is
logged or put in an error message.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from . import config as config_module
from .config import SESSION_HEADER, USER_AGENT
from .transport import KenariError, post_json

logger = logging.getLogger(__name__)

CHAT_PATH = "chat/completions"

Transport = Callable[..., dict[str, Any]]

# The lead's five probes of `answer("resep rendang")` took 3.9-30.7 s end to end,
# so one gateway attempt gets 120 s instead of the transport's 60 s default.
CHAT_TIMEOUT = 120

# One user-facing message for both unusable-response paths, in the persona's
# professional register.
_NO_ANSWER = "Saya belum menerima jawaban yang bisa dibaca. Coba lagi."


class ChatError(KenariError):
    """The chat endpoint answered, but without usable assistant text."""


def chat_completion(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    config: config_module.OpenCodeConfig | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    reasoning_effort: str = "none",
    transport: Transport | None = None,
) -> dict[str, Any]:
    """Send `messages` (and optional `tools`) and return the raw `choice['message']`."""
    cfg = config or config_module.chef_config()
    payload: dict[str, Any] = {
        "model": model or cfg.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": reasoning_effort,
    }
    if tools:
        payload["tools"] = tools
    post = transport or post_json
    data = post(
        cfg.endpoint(CHAT_PATH),
        payload,
        api_key=cfg.api_key,
        timeout=CHAT_TIMEOUT,
        extra_headers={"User-Agent": USER_AGENT, SESSION_HEADER: cfg.session},
    )

    try:
        choice = data["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError):
        raise ChatError(_NO_ANSWER) from None
    finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
    if finish_reason == "length":
        raise ChatError(_NO_ANSWER)

    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    logger.info(
        "opencode chef model=%s input_tokens=%s output_tokens=%s",
        payload["model"],
        usage.get("input_tokens"),
        usage.get("output_tokens"),
    )
    return message


def chat(
    messages: list[dict[str, Any]],
    *,
    model: str | None = None,
    config: config_module.OpenCodeConfig | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    reasoning_effort: str = "none",
    transport: Transport | None = None,
) -> str:
    """Send `messages` to the chef gateway and return the assistant answer.

    Raises `KenariError` when the gateway cannot be reached and `ChatError` when
    the response has no assistant text or was cut at `max_tokens`
    (`finish_reason: "length"`). Neither message contains the API key.
    """
    message = chat_completion(
        messages,
        model=model,
        config=config,
        temperature=temperature,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        transport=transport,
    )
    text = (message.get("content") or "").strip() if isinstance(message, dict) else ""
    if not text:
        raise ChatError(_NO_ANSWER)
    return text
