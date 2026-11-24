"""HTTP POST seam shared by the chef client and the System One guardrail.

Only the stdlib is used: the repo does not need another HTTP dependency for two
JSON calls. Errors carry a short, user-readable message and never include the
request headers, so the bearer token cannot leak into a log line.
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
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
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
