"""Tests for `rag.vision`: ingredient extraction from uploaded photos."""

from __future__ import annotations

from rag import vision


def test_parse_ingredients_splits_deduplicates_and_handles_empty():
    assert vision.parse_ingredients("ayam, kentang, Ayam\n- wortel.") == [
        "ayam",
        "kentang",
        "wortel",
    ]
    assert vision.parse_ingredients("TIDAK_ADA_BAHAN") == []
    assert vision.parse_ingredients("") == []


def test_extract_ingredients_sends_multimodal_data_url():
    seen = []

    def fake_chat(messages):
        seen.append(messages)
        return "kentang, telur, cabai merah"

    result = vision.extract_ingredients(
        b"\x89PNG\r\n\x1a\npngdata", "image/png", chat_fn=fake_chat
    )

    assert result == ["kentang", "telur", "cabai merah"]
    content = seen[0][0]["content"]
    assert content[0] == {"type": "text", "text": vision.VISION_PROMPT}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_extract_ingredients_rejects_oversized_image_before_calling_chat():
    import pytest

    called = False

    def fail_if_called(messages):
        nonlocal called
        called = True
        return "kentang"

    oversized = b"x" * (vision.MAX_IMAGE_BYTES + 1)
    with pytest.raises(vision.ImageTooLargeError):
        vision.extract_ingredients(oversized, "image/png", chat_fn=fail_if_called)

    assert called is False


def test_extract_ingredients_rejects_non_image_magic_bytes():
    import pytest

    called = False

    def fail_if_called(messages):
        nonlocal called
        called = True
        return "kentang"

    with pytest.raises(vision.InvalidImageError):
        vision.extract_ingredients(b"<html>not an image</html>", "image/png", chat_fn=fail_if_called)

    assert called is False
