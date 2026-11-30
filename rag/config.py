from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

DEFAULT_OPENCODE_BASE_URL = "https://opencode.ai/zen/go/v1"
DEFAULT_OPENCODE_MODEL = "deepseek-v4.1-flash"
DEFAULT_GUARDRAIL_MODEL = "jev-1.14"
DEFAULT_OPENCODE_SESSION = "project-nlp-rag-session"
DEFAULT_KENARI_EMBEDDING_MODEL = "qwen3-embedding-0.6b"
USER_AGENT = "project-nlp-rag/1.0"
SESSION_HEADER = "x-opencode-session"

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
    base_url: str
    api_key: str = field(repr=False)
    model: str = DEFAULT_KENARI_EMBEDDING_MODEL

    def endpoint(self, path: str) -> str:
        return _endpoint(self.base_url, path)


def embedding_config(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> KenariEmbeddingConfig:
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
