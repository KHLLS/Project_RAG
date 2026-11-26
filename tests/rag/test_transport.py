"""Contract tests for rag.transport.post_json: headers, keep-alive, secret safety."""

import json

import httpx
import pytest

from rag import transport
from rag.transport import KenariError, post_json


def _mock_client(monkeypatch, handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(transport, "_client", client)
    return client


def test_extra_headers_are_merged_into_the_request(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        return httpx.Response(200, json={"ok": True})

    _mock_client(monkeypatch, handler)

    post_json(
        "https://opencode.ai/zen/go/v1/chat/completions",
        {"model": "m"},
        api_key="oc-secret",
        extra_headers={
            "User-Agent": "project-nlp-rag/1.0",
            "x-opencode-session": "sesi-a",
        },
    )

    headers = {k.lower(): v for k, v in seen["headers"].items()}
    assert headers["authorization"] == "Bearer oc-secret"
    assert headers["user-agent"] == "project-nlp-rag/1.0"
    assert headers["x-opencode-session"] == "sesi-a"
    assert headers["content-type"] == "application/json"


def test_request_body_is_json(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"ok": True})

    _mock_client(monkeypatch, handler)

    post_json("https://example.test/chat", {"model": "m"}, api_key="k")

    assert seen["body"] == {"model": "m"}


def test_http_error_does_not_leak_key_or_extra_headers(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "forbidden"})

    _mock_client(monkeypatch, handler)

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
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    _mock_client(monkeypatch, handler)

    with pytest.raises(KenariError, match="tidak bisa dihubungi"):
        post_json("https://example.test/chat", {}, api_key="oc-secret")


def test_get_client_reuses_persistent_httpx_client(monkeypatch):
    monkeypatch.setattr(transport, "_client", None)
    try:
        first = transport._get_client()
        second = transport._get_client()
        assert first is second
        assert not first.is_closed
    finally:
        transport.close_client()
