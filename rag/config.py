"""Configuration seams: `.env` reading, Kenari credentials, `PG_DSN`.

Secrets stay in the environment or in the git-ignored `.env`; nothing here logs
or embeds a key. `parse_env` is a tiny `.env` reader rather than a new
dependency, and it strips the inline comment the Kenari line carries
(`https://kenari.id/v1 # openAI compatible`, spec A8 prasyarat).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_BASE_URL = "https://kenari.id/v1"
DEFAULT_CHEF_MODEL = "deepseek-v4-1-flash"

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


@dataclass(frozen=True)
class KenariConfig:
    """Kenari base URL, key and chef model. The key never appears in `repr`."""

    base_url: str
    api_key: str = field(repr=False)
    chef_model: str = DEFAULT_CHEF_MODEL

    def endpoint(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"


def kenari_config(
    *, env: dict[str, str] | None = None, env_file: str | Path = ENV_FILE
) -> KenariConfig:
    values = load_env(env=env, env_file=env_file)
    api_key = values.get("KENARI_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "KENARI_API_KEY tidak ditemukan. Isi variabel environment atau baris "
            "KENARI_API_KEY di .env repo (berkas itu tidak masuk git)."
        )
    base_url = values.get("KENARI_BASE_URL", "").strip() or DEFAULT_BASE_URL
    chef_model = values.get("KENARI_CHEF_MODEL", "").strip() or DEFAULT_CHEF_MODEL
    return KenariConfig(
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        chef_model=chef_model,
    )


def pg_dsn(*, env: dict[str, str] | None = None) -> str:
    values = os.environ if env is None else env
    dsn = (values.get("PG_DSN") or "").strip()
    if not dsn:
        raise ConfigError(
            "PG_DSN belum diset. Arahkan ke container pgvector proyek "
            "(postgresql://…@127.0.0.1:5433/nlp_recipes)."
        )
    return dsn
