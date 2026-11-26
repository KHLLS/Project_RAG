"""Vision ingredient extraction for photo-based recipe recommendations.

Users can upload or snap a photo of ingredients they have on hand. One short
multimodal call lists the visible Indonesian cooking ingredients, which then
feed the standard discovery + retrieval + chef pipeline.
"""

from __future__ import annotations

import base64
import logging
from typing import Any

from .expand import ChatFn, clean_list_items, run_short_chat
from .transport import KenariError

logger = logging.getLogger(__name__)

ALLOWED_MIME_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
MAX_INGREDIENTS = 12
MAX_INGREDIENT_CHARS = 50
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_TOO_LARGE_REPLY = (
    "Ukuran foto terlalu besar (maksimal 5 MB). Perkecil atau ambil foto lain."
)
IMAGE_UNREADABLE_REPLY = (
    "Format foto tidak didukung atau rusak. Unggah foto PNG, JPEG, atau WebP."
)


class ImageTooLargeError(KenariError):
    """Raised when an uploaded photo exceeds `MAX_IMAGE_BYTES`."""


class InvalidImageError(KenariError):
    """Raised when uploaded bytes do not match PNG, JPEG, or WebP headers."""


VISION_PROMPT = (
    "Lihat foto bahan makanan atau masakan ini. Sebutkan HANYA daftar nama bahan "
    "masakan yang terlihat jelas (dalam bahasa Indonesia, misal: ayam, kentang, "
    "wortel, bawang merah, cabai), dipisahkan koma dalam satu baris, tanpa "
    "penjelasan atau kalimat lain. Jika tidak ada bahan makanan atau gambar tidak "
    "jelas, jawab persis: TIDAK_ADA_BAHAN"
)


def is_valid_image_bytes(image_bytes: bytes) -> bool:
    """Check PNG, JPEG, or WebP magic bytes."""
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return True
    return len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP"


def normalize_mime_type(mime_type: str | None) -> str:
    """Return a supported image MIME type, normalizing `image/jpg` -> `image/jpeg`."""
    cleaned = (mime_type or "").split(";", 1)[0].strip().lower()
    if cleaned == "image/jpg":
        return "image/jpeg"
    if cleaned in ALLOWED_MIME_TYPES:
        return cleaned
    return "image/jpeg"


def parse_ingredients(reply: str, *, limit: int = MAX_INGREDIENTS) -> list[str]:
    """Extract clean, deduplicated ingredient names from a vision model reply."""
    text = (reply or "").strip()
    if not text or "TIDAK_ADA_BAHAN" in text.upper():
        return []
    return clean_list_items(
        text,
        limit=limit,
        max_chars=MAX_INGREDIENT_CHARS,
        split_pattern=r"[,\n]+",
    )


def image_data_url(image_bytes: bytes, mime_type: str | None = "image/jpeg") -> str:
    """Encode `image_bytes` as a base64 data URL with normalized MIME type."""
    mime = normalize_mime_type(mime_type)
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def extract_ingredients(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    *,
    chat_fn: ChatFn | None = None,
) -> list[str]:
    """Identify visible cooking ingredients from `image_bytes`."""
    if not image_bytes:
        return []
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageTooLargeError(IMAGE_TOO_LARGE_REPLY)
    if not is_valid_image_bytes(image_bytes):
        raise InvalidImageError(IMAGE_UNREADABLE_REPLY)
    data_url = image_data_url(image_bytes, mime_type)
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]
    reply = run_short_chat(messages, max_tokens=120, chat_fn=chat_fn)
    ingredients = parse_ingredients(reply)
    logger.info("vision ingredients_count=%d", len(ingredients))
    return ingredients
