"""Query expansion for recommendation questions.

RAG is a knowledge base, not the answer itself. When a user asks for dishes
"like rendang but with broth", the literal sentence embeds close to rendang
itself and the embedding cannot read "bukan". One short model call names a few
candidate dishes, and each name is then searched in the collection.

Best effort by design: any failure returns no extra queries, so retrieval falls
back to the user's own words and the turn never fails because of this step.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from . import client

logger = logging.getLogger(__name__)

MAX_QUERIES = 3
MAX_DISH_NAME_CHARS = 60

EXPAND_PROMPT = (
    "Anda membantu pencarian resep masakan rumahan Indonesia. Dari permintaan "
    f"pengguna, tulis {MAX_QUERIES} nama hidangan yang paling cocok sebagai "
    "jawaban, satu nama per baris, tanpa nomor, tanpa penjelasan. Jangan menulis "
    "hidangan yang pengguna katakan tidak mau."
)

_LIST_MARK = re.compile(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s*")

ChatFn = Callable[..., str]


def clean_list_items(
    reply: str,
    *,
    limit: int,
    max_chars: int,
    split_pattern: str = r"\n+",
) -> list[str]:
    """Parse short, deduplicated list items from a model reply."""
    seen: set[str] = set()
    items: list[str] = []
    for raw in re.split(split_pattern, reply or ""):
        name = _LIST_MARK.sub("", raw).strip().strip("*").strip().rstrip(".")
        key = name.casefold()
        if not name or len(name) > max_chars or key in seen:
            continue
        seen.add(key)
        items.append(name)
        if len(items) == limit:
            break
    return items


def run_short_chat(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int,
    chat_fn: ChatFn | None = None,
) -> str:
    """Invoke `chat_fn` (or `client.chat`) with deterministic `temperature=0.0`."""
    chat: Any = chat_fn or client.chat
    if chat_fn is None:
        return chat(messages, max_tokens=max_tokens, temperature=0.0)
    return chat(messages)


def parse_queries(reply: str, *, limit: int = MAX_QUERIES) -> list[str]:
    """Dish names from a model reply: one per line, bullets stripped, deduplicated."""
    return clean_list_items(reply, limit=limit, max_chars=MAX_DISH_NAME_CHARS)


def expand_queries(question: str, *, chat_fn: ChatFn | None = None) -> list[str]:
    """Up to `MAX_QUERIES` candidate dish names for `question`, or `[]` on any failure."""
    messages = [
        {"role": "system", "content": EXPAND_PROMPT},
        {"role": "user", "content": question},
    ]
    try:
        reply = run_short_chat(messages, max_tokens=80, chat_fn=chat_fn)
    except Exception:
        logger.warning("query expansion skipped: model call failed")
        return []
    return parse_queries(reply)
