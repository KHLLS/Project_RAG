"""Configuration seams: `.env` reading, OpenCode Go credentials, `PG_DSN`.

Secrets stay in the environment or in the git-ignored `.env`; nothing here logs
or embeds a key. `parse_env` is a tiny `.env` reader rather than a new
dependency, and it strips the inline comment those lines carry
(`https://opencode.ai/zen/go/v1 # gateway`, spec A8 prasyarat).

One gateway serves both chat roles (ADR 0004): `chef_config()` returns the
chat-completions model the chef writes with, `guardrail_config()` returns the
`decision` model System One gates with. They share `OPENCODE_API_KEY`,
`OPENCODE_BASE_URL`, and `OPENCODE_SESSION`, and differ only in the model env
var, so a missing OpenCode key cannot silently fall back to another provider.

Embeddings are separate again (ADR 0005): `embedding_config()` reads the Kenari
`/embeddings` endpoint with its own `KENARI_API_KEY`, so embedding traffic does
not borrow the OpenCode gateway or its credentials.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# OpenCode Go gateway, shared by the chef (ADR 0003) and the guardrail
# (ADR 0004). `jev-1.14` is a `decision` model, so it may only be called through
# `/systemone`; the chef stays on a chat-completions model. The session header is
# required by the host and stable per app session.
DEFAULT_OPENCODE_BASE_URL = "https://opencode.ai/zen/go/v1"
DEFAULT_OPENCODE_MODEL = "deepseek-v4.1-flash"
DEFAULT_GUARDRAIL_MODEL = "jev-1.14"
DEFAULT_OPENCODE_SESSION = "project-nlp-rag-session"
DEFAULT_KENARI_EMBEDDING_MODEL = "qwen3-embedding-0.6b"
USER_AGENT = "project-nlp-rag/1.0"
SESSION_HEADER = "x-opencode-session"

# A comment starts at whitespace followed by `#`, the usual .env rule. A `#`
# glued to a value is data, so an API key containing `#` is not truncated.
_INLINE_COMMENT = re.compile(r"\s+#")


class ConfigError(RuntimeError):
    """Raised when a required setting is missing, with a user-readable message."""


def parse_env(text: str) -> dict[str, str]:
    """Parse `.env` text into a dict, dropping comments and inline comments."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        values[key] = _INLINE_COMMENT.split(value.strip(), maxsplit=1)[0].strip()
    return values


def read_env_file(path: str | Path = ENV_FILE) -> dict[str, str]:
    """Read the repo `.env` if present. A missing file is not an error."""
    env_path = Path(path)
    if not env_path.is_file():
        return {}
    return parse_env(env_path.read_text(encoding="utf-8"))


def load_env(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> dict[str, str]:
    """Settings precedence: process environment, then `.env`.

    Passing `env` explicitly is authoritative: the file is not merged in, so a
    test that passes `{}` cannot accidentally pick up real credentials.
    """
    if env is not None:
        return {key: ("" if value is None else str(value)) for key, value in env.items()}
    merged = read_env_file(env_file)
    merged.update(os.environ)
    return merged


def _endpoint(base_url: str, path: str) -> str:
    """Join a base URL and a path without doubling or dropping the slash."""
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


@dataclass(frozen=True)
class OpenCodeConfig:
    """One OpenCode Go endpoint: base URL, key, model, and session header.

    The key never appears in `repr`. The chef uses a chat-completions model and
    the guardrail a `decision` model; nothing else about the endpoint differs.
    """

    base_url: str
    api_key: str = field(repr=False)
    model: str = DEFAULT_OPENCODE_MODEL
    session: str = DEFAULT_OPENCODE_SESSION

    def endpoint(self, path: str) -> str:
        return _endpoint(self.base_url, path)


def _opencode_config(
    *, env: dict[str, str] | None, env_file: str | Path, model_var: str, default_model: str
) -> OpenCodeConfig:
    values = load_env(env=env, env_file=env_file)
    api_key = values.get("OPENCODE_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "OPENCODE_API_KEY tidak ditemukan. Isi variabel environment atau baris "
            "OPENCODE_API_KEY di .env repo (berkas itu tidak masuk git). Kunci "
            "tersebut dipakai koki dan guardrail."
        )
    base_url = values.get("OPENCODE_BASE_URL", "").strip() or DEFAULT_OPENCODE_BASE_URL
    model = values.get(model_var, "").strip() or default_model
    session = values.get("OPENCODE_SESSION", "").strip() or DEFAULT_OPENCODE_SESSION
    return OpenCodeConfig(
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        model=model,
        session=session,
    )


def chef_config(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> OpenCodeConfig:
    """Read the chef's chat model settings from OpenCode Go."""
    return _opencode_config(
        env=env,
        env_file=env_file,
        model_var="OPENCODE_CHEF_MODEL",
        default_model=DEFAULT_OPENCODE_MODEL,
    )


def guardrail_config(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> OpenCodeConfig:
    """Read the System One guardrail's `decision` model from OpenCode Go."""
    return _opencode_config(
        env=env,
        env_file=env_file,
        model_var="OPENCODE_GUARDRAIL_MODEL",
        default_model=DEFAULT_GUARDRAIL_MODEL,
    )


@dataclass(frozen=True)
class KenariEmbeddingConfig:
    """One Kenari `/embeddings` endpoint: base URL, key, and model name.

    The key never appears in `repr`. The model is a fixed-width embedding model;
    the API ignores `dimensions`, so the client never asks for another width and
    the schema's `vector(1024)` stays the only shape it can receive.
    """

    base_url: str
    api_key: str = field(repr=False)
    model: str = DEFAULT_KENARI_EMBEDDING_MODEL

    def endpoint(self, path: str) -> str:
        return _endpoint(self.base_url, path)


def embedding_config(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> KenariEmbeddingConfig:
    """Read the Kenari embedding endpoint and model (ADR 0005).

    Errors name the missing variable only: the base URL may already carry a key
    in a query string, so no error message echoes a value from the environment.
    """
    values = load_env(env=env, env_file=env_file)
    api_key = values.get("KENARI_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "KENARI_API_KEY tidak ditemukan. Isi variabel environment atau baris "
            "KENARI_API_KEY di .env repo (berkas itu tidak masuk git). Kunci "
            "tersebut dipakai embedding Qwen3."
        )
    base_url = values.get("KENARI_BASE_URL", "").strip()
    if not base_url:
        raise ConfigError(
            "KENARI_BASE_URL tidak ditemukan. Isi variabel environment atau baris "
            "KENARI_BASE_URL di .env repo (berkas itu tidak masuk git)."
        )
    model = (
        values.get("KENARI_EMBEDDING_MODEL", "").strip()
        or DEFAULT_KENARI_EMBEDDING_MODEL
    )
    return KenariEmbeddingConfig(
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        model=model,
    )


def pg_dsn(*, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE) -> str:
    values = load_env(env=env, env_file=env_file)
    dsn = (values.get("PG_DSN") or "").strip()
    if not dsn:
        raise ConfigError(
            "PG_DSN belum diset. Arahkan ke container pgvector proyek "
            "(postgresql://…@127.0.0.1:5433/nlp_recipes)."
        )
    return dsn
