"""Contract tests for rag.transport.post_json: headers in, secrets out of errors."""

import json
import urllib.error

import pytest

from rag import transport
from rag.transport import KenariError, post_json


class FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _capture(monkeypatch, *, body=b'{"ok": true}', error=None):
    seen = {}

    def fake_urlopen(request, timeout=None):
        seen["request"] = request
        seen["timeout"] = timeout
        if error is not None:
            raise error
        return FakeResponse(body)

    monkeypatch.setattr(transport.urllib.request, "urlopen", fake_urlopen)
    return seen


def test_extra_headers_are_merged_into_the_request(monkeypatch):
    seen = _capture(monkeypatch)

    post_json(
        "https://opencode.ai/zen/go/v1/chat/completions",
        {"model": "m"},
        api_key="oc-secret",
        extra_headers={
            "User-Agent": "project-nlp-rag/1.0",
            "x-opencode-session": "sesi-a",
        },
    )

    headers = {k.lower(): v for k, v in seen["request"].header_items()}
    assert headers["authorization"] == "Bearer oc-secret"
    assert headers["user-agent"] == "project-nlp-rag/1.0"
    assert headers["x-opencode-session"] == "sesi-a"
    assert headers["content-type"] == "application/json"


def test_request_body_is_json(monkeypatch):
    seen = _capture(monkeypatch)

    post_json("https://example.test/chat", {"model": "m"}, api_key="k")

    assert json.loads(seen["request"].data.decode("utf-8")) == {"model": "m"}


def test_http_error_does_not_leak_key_or_extra_headers(monkeypatch):
    error = urllib.error.HTTPError(
        "https://opencode.ai/zen/go/v1/chat/completions",
        403,
        "Forbidden",
        {},
        None,
    )
    _capture(monkeypatch, error=error)

    with pytest.raises(KenariError) as excinfo:
        post_json(
            "https://opencode.ai/zen/go/v1/chat/completions",
            {},
            api_key="oc-secret",
            extra_headers={
                "User-Agent": "project-nlp-rag/1.0",
                "x-opencode-session": "sesi-a",
            },
        )

    message = str(excinfo.value)
    assert "oc-secret" not in message
    assert "sesi-a" not in message
    assert "project-nlp-rag/1.0" not in message


def test_transport_error_message_is_stable(monkeypatch):
    _capture(monkeypatch, error=urllib.error.URLError("boom"))

    with pytest.raises(KenariError, match="tidak bisa dihubungi"):
        post_json("https://example.test/chat", {}, api_key="oc-secret")
