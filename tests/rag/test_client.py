"""Contract tests for rag.client.chat: URL, model, payload, error modes."""

import pytest

from rag import client
from rag.config import kenari_config
from rag.transport import KenariError


class Recorder:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, payload, *, api_key):
        self.calls.append({"url": url, "payload": payload, "api_key": api_key})
        return self.response


def _config(**overrides):
    env = {"KENARI_API_KEY": "kn-secret"}
    env.update(overrides)
    return kenari_config(env=env)


def test_chat_posts_to_chat_completions_with_default_model():
    recorder = Recorder({"choices": [{"message": {"content": "  Halo.  "}}]})

    text = client.chat(
        [{"role": "user", "content": "resep rendang"}],
        config=_config(),
        transport=recorder,
    )

    assert text == "Halo."
    call = recorder.calls[0]
    assert call["url"] == "https://kenari.id/v1/chat/completions"
    assert call["payload"]["model"] == "deepseek-v4-1-flash"
    assert call["payload"]["messages"][0]["content"] == "resep rendang"


def test_chat_model_override_and_env_override():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], model="ganti-model", config=_config(), transport=recorder)
    client.chat(
        [],
        config=_config(KENARI_CHEF_MODEL="dari-env"),
        transport=recorder,
    )

    assert recorder.calls[0]["payload"]["model"] == "ganti-model"
    assert recorder.calls[1]["payload"]["model"] == "dari-env"


def test_api_key_never_lands_in_the_payload():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(), transport=recorder)

    assert "kn-secret" not in str(recorder.calls[0]["payload"])


def test_missing_content_raises_chat_error():
    recorder = Recorder({"choices": []})

    with pytest.raises(client.ChatError) as excinfo:
        client.chat([], config=_config(), transport=recorder)

    assert str(excinfo.value) == (
        "Saya belum menerima jawaban yang bisa dibaca. Coba lagi."
    )
    assert "Koki" not in str(excinfo.value)
    assert "Kak" not in str(excinfo.value)


def test_empty_content_raises_chat_error():
    recorder = Recorder({"choices": [{"message": {"content": "   "}}]})

    with pytest.raises(client.ChatError) as excinfo:
        client.chat([], config=_config(), transport=recorder)

    assert str(excinfo.value) == (
        "Saya belum menerima jawaban yang bisa dibaca. Coba lagi."
    )
    assert "Koki" not in str(excinfo.value)
    assert "Kak" not in str(excinfo.value)


def test_gateway_error_propagates_as_kenari_error():
    def boom(url, payload, *, api_key):
        raise KenariError("Layanan resep sedang sibuk. Coba lagi sebentar lagi.")

    with pytest.raises(KenariError, match="sibuk"):
        client.chat([], config=_config(), transport=boom)


def test_usage_is_logged_without_the_key(caplog):
    recorder = Recorder(
        {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"input_tokens": 42, "output_tokens": 7},
        }
    )

    with caplog.at_level("INFO", logger="rag.client"):
        client.chat([], config=_config(), transport=recorder)

    assert "input_tokens=42" in caplog.text
    assert "output_tokens=7" in caplog.text
    assert "kn-secret" not in caplog.text
