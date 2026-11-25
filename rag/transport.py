"""HTTP POST seam shared by the chef client and the System One guardrail.

Only the stdlib is used: the repo does not need another HTTP dependency for two
JSON calls. `extra_headers` carries what a gateway requires beyond the bearer
token (OpenCode Go needs `User-Agent` and `x-opencode-session`). Errors carry a
short, user-readable message built from the status code only and never include
the request headers, so neither the bearer token nor a session id can leak into
a log line.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

DEFAULT_TIMEOUT = 60


class KenariError(RuntimeError):
    """Kenari could not be reached or answered with a non-2xx status."""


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
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise KenariError(_error_message(exc.code)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise KenariError(
            "Layanan resep sedang tidak bisa dihubungi. Coba lagi sebentar lagi."
        ) from exc

    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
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
