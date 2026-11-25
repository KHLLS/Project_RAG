"""Contract tests for rag.client.chat: URL, model, session header, error modes."""

import pytest

from rag import client
from rag.config import chef_config
from rag.transport import KenariError


class Recorder:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, payload, *, api_key, timeout=None, extra_headers=None):
        self.calls.append(
            {
                "url": url,
                "payload": payload,
                "api_key": api_key,
                "timeout": timeout,
                "extra_headers": extra_headers or {},
            }
        )
        return self.response


def _config(**overrides):
    env = {"OPENCODE_API_KEY": "oc-secret"}
    env.update(overrides)
    return chef_config(env=env)


# Measured 25 Nov 2026 with the chef prompt for `resep rendang`: the Kenari probe
# needed 3.372 completion tokens (reasoning inside it) and its 600-token run
# ended at `finish_reason: length` with empty text. On OpenCode Go the same probe
# produced 679-858 characters of answer text. The fake gateway replays the worst
# successful run, so this test fails if the budget drops under the measured need
# instead of re-recording a lucky short run.
RENDANG_COMPLETION_TOKENS = 3372
RENDANG_ANSWER = (
    "Rendang daging (kategori: sapi)\n"
    "1. Haluskan bumbu, lalu tumis sampai harum.\n"
    "2. Masukkan daging dan santan, masak sampai kuah menyusut."
)


class RendangGateway(Recorder):
    """Recorder that answers like the 25 Nov probe of `resep rendang`."""

    def __init__(self):
        super().__init__(None)
        self.finish_reason = None

    def __call__(self, url, payload, *, api_key, timeout=None, extra_headers=None):
        self.calls.append(
            {
                "url": url,
                "payload": payload,
                "api_key": api_key,
                "timeout": timeout,
                "extra_headers": extra_headers or {},
            }
        )
        if payload["max_tokens"] < RENDANG_COMPLETION_TOKENS:
            self.finish_reason = "length"
            return {
                "choices": [
                    {
                        "message": {"content": None, "reasoning_content": "..."},
                        "finish_reason": "length",
                    }
                ]
            }
        self.finish_reason = "stop"
        return {
            "choices": [
                {"message": {"content": RENDANG_ANSWER}, "finish_reason": "stop"}
            ],
            "usage": {"input_tokens": 1201, "output_tokens": 1500},
        }


def test_chat_posts_to_opencode_go_with_default_model():
    recorder = Recorder({"choices": [{"message": {"content": "  Halo.  "}}]})

    text = client.chat(
        [{"role": "user", "content": "resep rendang"}],
        config=_config(),
        transport=recorder,
    )

    assert text == "Halo."
    call = recorder.calls[0]
    assert call["url"] == "https://opencode.ai/zen/go/v1/chat/completions"
    assert call["payload"]["model"] == "deepseek-v4.1-flash"
    assert call["payload"]["messages"][0]["content"] == "resep rendang"
    assert call["api_key"] == "oc-secret"


def test_chat_sends_user_agent_and_session_header():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(), transport=recorder)

    headers = {k.lower(): v for k, v in recorder.calls[0]["extra_headers"].items()}
    assert headers["x-opencode-session"] == "project-nlp-rag-session"
    assert headers["user-agent"] == client.USER_AGENT
    assert headers["user-agent"].strip() != ""


def test_chat_gives_the_gateway_a_120_second_budget():
    """Five lead probes of `answer("resep rendang")` took 3.9-30.7 s end to end."""
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(), transport=recorder)

    assert recorder.calls[0]["timeout"] == 120


def test_session_header_can_be_overridden_by_env():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(OPENCODE_SESSION="sesi-b"), transport=recorder)

    headers = {k.lower(): v for k, v in recorder.calls[0]["extra_headers"].items()}
    assert headers["x-opencode-session"] == "sesi-b"


def test_rendang_prompt_gets_text_not_only_reasoning():
    gateway = RendangGateway()

    text = client.chat(
        [{"role": "user", "content": "resep rendang"}],
        config=_config(),
        transport=gateway,
    )

    assert gateway.finish_reason == "stop"
    assert len(text) > 0
    assert text == RENDANG_ANSWER
    assert gateway.calls[0]["payload"]["max_tokens"] >= RENDANG_COMPLETION_TOKENS


def test_chat_disables_reasoning_by_default():
    """The 25 Nov probe spent 13-20 s on reasoning before any answer text."""
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(), transport=recorder)

    assert recorder.calls[0]["payload"]["reasoning_effort"] == "none"


def test_reasoning_effort_can_be_overridden_for_a_probe():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat(
        [], config=_config(), reasoning_effort="low", transport=recorder
    )

    assert recorder.calls[0]["payload"]["reasoning_effort"] == "low"


def test_reasoning_content_is_never_merged_into_the_answer():
    """A response that still carries `reasoning_content` reads `content` only."""
    recorder = Recorder(
        {
            "choices": [
                {
                    "message": {
                        "reasoning_content": "Let me think about rendang.",
                        "content": "Rendang daging (kategori: sapi)",
                    },
                    "finish_reason": "stop",
                }
            ]
        }
    )

    text = client.chat([], config=_config(), transport=recorder)

    assert text == "Rendang daging (kategori: sapi)"
    assert "think" not in text


def test_truncated_reasoning_run_still_raises_chat_error():
    recorder = Recorder(
        {
            "choices": [
                {
                    "message": {
                        "reasoning_content": "x" * 50,
                        "content": "Rendang",
                    },
                    "finish_reason": "length",
                }
            ]
        }
    )

    with pytest.raises(client.ChatError):
        client.chat([], config=_config(), transport=recorder)


def test_chat_model_override_and_env_override():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], model="ganti-model", config=_config(), transport=recorder)
    client.chat(
        [],
        config=_config(OPENCODE_CHEF_MODEL="dari-env"),
        transport=recorder,
    )

    assert recorder.calls[0]["payload"]["model"] == "ganti-model"
    assert recorder.calls[1]["payload"]["model"] == "dari-env"


def test_api_key_never_lands_in_the_payload_or_headers():
    recorder = Recorder({"choices": [{"message": {"content": "ok"}}]})

    client.chat([], config=_config(), transport=recorder)

    call = recorder.calls[0]
    assert "oc-secret" not in str(call["payload"])
    assert "oc-secret" not in str(call["extra_headers"])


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


def test_truncated_answer_raises_chat_error_even_when_text_exists():
    """A run cut at `max_tokens` is a broken answer, not a short one."""
    recorder = Recorder(
        {
            "choices": [
                {
                    "message": {"content": "Rendang daging (kategori: sapi)\n1. Haluskan"},
                    "finish_reason": "length",
                }
            ]
        }
    )

    with pytest.raises(client.ChatError) as excinfo:
        client.chat([], config=_config(), transport=recorder)

    assert str(excinfo.value) == (
        "Saya belum menerima jawaban yang bisa dibaca. Coba lagi."
    )


def test_gateway_error_propagates_as_kenari_error():
    def boom(url, payload, *, api_key, timeout=None, extra_headers=None):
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
        client.chat(
            [], config=_config(OPENCODE_SESSION="sesi-b"), transport=recorder
        )

    assert "input_tokens=42" in caplog.text
    assert "output_tokens=7" in caplog.text
    assert "oc-secret" not in caplog.text
    assert "sesi-b" not in caplog.text
