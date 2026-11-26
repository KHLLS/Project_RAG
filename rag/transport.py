"""HTTP POST seam shared by the chef client, embeddings, and System One guardrail.

Uses a persistent `httpx.Client` (HTTP keep-alive pool) so consecutive calls to
OpenCode Go and Kenari reuse TLS/TCP connections instead of handshaking on every
turn. `extra_headers` carries what a gateway requires beyond the bearer token
(OpenCode Go needs `User-Agent` and `x-opencode-session`). Errors carry a short,
user-readable message built from the status code only and never include request
headers, so neither the bearer token nor a session id can leak into a log line.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx

DEFAULT_TIMEOUT = 60

_client_lock = threading.Lock()
_client: httpx.Client | None = None


class KenariError(RuntimeError):
    """Kenari or OpenCode could not be reached or answered with a non-2xx status."""


def _get_client() -> httpx.Client:
    global _client
    if _client is None or _client.is_closed:
        with _client_lock:
            if _client is None or _client.is_closed:
                _client = httpx.Client(
                    limits=httpx.Limits(
                        max_keepalive_connections=10,
                        max_connections=20,
                        keepalive_expiry=120.0,
                    ),
                )
    return _client


def close_client() -> None:
    """Close the shared keep-alive HTTP client if open."""
    global _client
    with _client_lock:
        if _client is not None and not _client.is_closed:
            _client.close()
        _client = None


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    api_key: str,
    timeout: int = DEFAULT_TIMEOUT,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    try:
        response = _get_client().post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout,
        )
    except (httpx.HTTPError, TimeoutError, OSError) as exc:
        raise KenariError(
            "Layanan resep sedang tidak bisa dihubungi. Coba lagi sebentar lagi."
        ) from exc

    if response.status_code >= 400:
        raise KenariError(_error_message(response.status_code)) from None

    try:
        data = response.json()
    except (ValueError, UnicodeDecodeError) as exc:
        raise KenariError(
            "Layanan resep mengirim jawaban yang tidak bisa dibaca. Coba lagi."
        ) from exc
    if not isinstance(data, dict):
        raise KenariError(
            "Layanan resep mengirim jawaban yang tidak bisa dibaca. Coba lagi."
        )
    return data


def _error_message(status: int) -> str:
    if status in (401, 403):
        return "Kunci layanan resep ditolak. Hubungi pemilik aplikasi."
    if status == 402:
        return "Saldo layanan resep habis. Hubungi pemilik aplikasi."
    if status == 429:
        return "Layanan resep sedang sibuk. Coba lagi sebentar lagi."
    if status >= 500:
        return "Layanan resep sedang bermasalah. Coba lagi sebentar lagi."
    return f"Layanan resep menolak permintaan (HTTP {status}). Coba lagi."
