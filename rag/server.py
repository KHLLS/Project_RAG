"""Minimal HTTP backend for deploying the RAG core on Railway."""

from __future__ import annotations

import base64
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from rag import answer as rag_answer


def handle_ask(payload: dict[str, Any]) -> dict[str, Any]:
    image = None
    image_b64 = payload.get("image_b64")
    if isinstance(image_b64, str) and image_b64:
        image = (
            base64.b64decode(image_b64),
            str(payload.get("image_mime") or "image/jpeg"),
        )
    ans = rag_answer.answer(
        str(payload.get("query") or ""),
        last_recipe_id=payload.get("last_recipe_id"),
        pinned_recipe_id=payload.get("pinned_recipe_id"),
        in_conversation=bool(payload.get("in_conversation", False)),
        history=payload.get("history"),
        image=image,
    )
    return {
        "answer": ans.answer,
        "sources": [s.as_dict() for s in ans.sources],
        "route": ans.route,
        "recipe_id": ans.recipe_id,
        "discovery": ans.discovery,
    }


def _authorized(headers: Any, expected_key: str) -> bool:
    if not expected_key:
        return True
    auth = (headers.get("Authorization") or "").strip()
    if not auth.startswith("Bearer "):
        return False
    return hmac.compare_digest(auth[7:].strip(), expected_key)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/ask":
            self._send_json(404, {"error": "not found"})
            return
        expected = os.getenv("BACKEND_API_KEY", "").strip()
        if not _authorized(self.headers, expected):
            self._send_json(401, {"error": "unauthorized"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "invalid json"})
            return
        result = handle_ask(payload if isinstance(payload, dict) else {})
        self._send_json(200, result)

    def _send_json(self, code: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    port = int(os.getenv("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
