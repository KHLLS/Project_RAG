"""Contract tests for rag.config: .env parsing, comment stripping, precedence."""

import pytest

from rag.config import (
    ConfigError,
    kenari_config,
    load_env,
    parse_env,
    pg_dsn,
)


def test_inline_comment_is_stripped_from_base_url(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "KENARI_API_KEY = kn-test\n"
        "KENARI_BASE_URL = https://kenari.id/v1 # openAI compatible\n",
        encoding="utf-8",
    )

    config = kenari_config(env_file=env_file)

    assert config.base_url == "https://kenari.id/v1"
    assert config.endpoint("chat/completions") == "https://kenari.id/v1/chat/completions"


def test_hash_glued_to_a_value_is_data_not_a_comment():
    values = parse_env("KENARI_API_KEY=abc#def\n# komentar penuh\n\n")
    assert values["KENARI_API_KEY"] == "abc#def"


def test_missing_key_raises_readable_config_error(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("KENARI_BASE_URL = https://kenari.id/v1\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="KENARI_API_KEY"):
        kenari_config(env_file=env_file)


def test_key_never_appears_in_repr():
    config = kenari_config(env={"KENARI_API_KEY": "kn-super-secret"})
    assert "kn-super-secret" not in repr(config)
    assert "kn-super-secret" not in str(config)


def test_chef_model_can_be_overridden_and_defaults_to_deepseek():
    default = kenari_config(env={"KENARI_API_KEY": "k"})
    override = kenari_config(
        env={"KENARI_API_KEY": "k", "KENARI_CHEF_MODEL": "model-final"}
    )
    assert default.chef_model == "deepseek-v4-1-flash"
    assert override.chef_model == "model-final"


def test_explicit_env_does_not_merge_the_repo_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("KENARI_API_KEY=kn-from-file\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        kenari_config(env={}, env_file=env_file)


def test_process_environment_wins_over_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("KENARI_API_KEY=kn-from-file\n", encoding="utf-8")
    monkeypatch.setenv("KENARI_API_KEY", "kn-from-process")

    merged = load_env(env=None, env_file=env_file)

    assert merged["KENARI_API_KEY"] == "kn-from-process"


def test_pg_dsn_missing_gives_actionable_message():
    with pytest.raises(ConfigError, match="PG_DSN"):
        pg_dsn(env={})


def test_pg_dsn_reads_value():
    assert pg_dsn(env={"PG_DSN": "postgresql://example"}) == "postgresql://example"
