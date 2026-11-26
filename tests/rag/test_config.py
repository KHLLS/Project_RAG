"""Contract tests for rag.config: .env parsing, comment stripping, precedence."""

import pytest

import rag.config as config_module
from rag.config import (
    ConfigError,
    KenariEmbeddingConfig,
    OpenCodeConfig,
    chef_config,
    embedding_config,
    guardrail_config,
    load_env,
    parse_env,
    pg_dsn,
)


def test_inline_comment_is_stripped_from_base_url(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENCODE_API_KEY = oc-test\n"
        "OPENCODE_BASE_URL = https://opencode.ai/zen/go/v1 # gateway OpenCode\n",
        encoding="utf-8",
    )

    config = chef_config(env_file=env_file)

    assert config.base_url == "https://opencode.ai/zen/go/v1"
    assert config.endpoint("chat/completions") == (
        "https://opencode.ai/zen/go/v1/chat/completions"
    )


def test_hash_glued_to_a_value_is_data_not_a_comment():
    values = parse_env("OPENCODE_API_KEY=abc#def\n# komentar penuh\n\n")
    assert values["OPENCODE_API_KEY"] == "abc#def"


def test_missing_key_raises_readable_config_error(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENCODE_BASE_URL = https://example.test/go/v1\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="OPENCODE_API_KEY"):
        chef_config(env_file=env_file)


def test_key_never_appears_in_repr():
    config = guardrail_config(env={"OPENCODE_API_KEY": "oc-super-secret"})
    assert "oc-super-secret" not in repr(config)
    assert "oc-super-secret" not in str(config)


def test_explicit_env_does_not_merge_the_repo_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENCODE_API_KEY=oc-from-file\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        chef_config(env={}, env_file=env_file)


def test_process_environment_wins_over_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENCODE_API_KEY=oc-from-file\n", encoding="utf-8")
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-from-process")

    merged = load_env(env=None, env_file=env_file)

    assert merged["OPENCODE_API_KEY"] == "oc-from-process"


def test_chef_config_defaults_to_opencode_go():
    config = chef_config(env={"OPENCODE_API_KEY": "oc-test"})

    assert config.base_url == "https://opencode.ai/zen/go/v1"
    assert config.endpoint("chat/completions") == (
        "https://opencode.ai/zen/go/v1/chat/completions"
    )
    assert config.model == "deepseek-v4.1-flash"
    assert config.session == "project-nlp-rag-session"
    assert "oc-test" not in repr(config)
    assert "oc-test" not in str(config)


def test_chef_config_reads_env_file_and_strips_inline_comment(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENCODE_API_KEY = oc-from-file\n"
        "OPENCODE_BASE_URL = https://example.test/go/v1 # gateway koki\n",
        encoding="utf-8",
    )

    config = chef_config(env_file=env_file)

    assert config.api_key == "oc-from-file"
    assert config.base_url == "https://example.test/go/v1"


def test_chef_config_missing_key_names_the_variable(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENCODE_BASE_URL = https://example.test/go/v1\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="OPENCODE_API_KEY"):
        chef_config(env_file=env_file)


def test_chef_config_model_and_session_can_be_overridden():
    config = chef_config(
        env={
            "OPENCODE_API_KEY": "oc-test",
            "OPENCODE_CHEF_MODEL": "model-final",
            "OPENCODE_SESSION": "sesi-tes",
        }
    )

    assert config.model == "model-final"
    assert config.session == "sesi-tes"


def test_guardrail_config_defaults_to_jev_on_the_same_gateway():
    config = guardrail_config(env={"OPENCODE_API_KEY": "oc-test"})

    assert isinstance(config, OpenCodeConfig)
    assert config.base_url == "https://opencode.ai/zen/go/v1"
    assert config.endpoint("systemone") == "https://opencode.ai/zen/go/v1/systemone"
    assert config.model == "jev-1.14"
    assert config.session == "project-nlp-rag-session"
    assert "oc-test" not in repr(config)


def test_guardrail_model_can_be_overridden_without_touching_the_chef():
    values = {
        "OPENCODE_API_KEY": "oc-test",
        "OPENCODE_CHEF_MODEL": "model-koki",
        "OPENCODE_GUARDRAIL_MODEL": "model-guardrail",
    }

    assert chef_config(env=values).model == "model-koki"
    assert guardrail_config(env=values).model == "model-guardrail"


def test_both_roles_share_key_base_url_and_session():
    values = {
        "OPENCODE_API_KEY": "oc-test",
        "OPENCODE_BASE_URL": "https://example.test/go/v1",
        "OPENCODE_SESSION": "sesi-bersama",
    }

    chef = chef_config(env=values)
    guard = guardrail_config(env=values)

    assert (chef.api_key, chef.base_url, chef.session) == (
        guard.api_key,
        guard.base_url,
        guard.session,
    )


def test_guardrail_config_missing_key_names_the_variable():
    with pytest.raises(ConfigError, match="OPENCODE_API_KEY"):
        guardrail_config(env={})


def test_user_agent_is_one_shared_constant():
    from rag import client

    assert config_module.USER_AGENT.strip()
    assert client.USER_AGENT is config_module.USER_AGENT


def test_session_header_is_one_shared_constant():
    from guardrails import systemone
    from rag import client

    assert config_module.SESSION_HEADER == "x-opencode-session"
    assert client.SESSION_HEADER is config_module.SESSION_HEADER
    assert systemone.SESSION_HEADER is config_module.SESSION_HEADER


def test_chef_config_alias_is_gone():
    assert not hasattr(config_module, "ChefConfig")


def test_kenari_gateway_names_are_gone():
    """The retired Kenari configuration must not come back through the seam."""
    import rag.client as client_module

    for name in (
        "KenariConfig",
        "kenari_config",
        "DEFAULT_BASE_URL",
        "DEFAULT_CHEF_MODEL",
    ):
        assert not hasattr(config_module, name), name
    assert not hasattr(client_module, "DEFAULT_MODEL")


def test_pg_dsn_missing_gives_actionable_message():
    with pytest.raises(ConfigError, match="PG_DSN"):
        pg_dsn(env={})


def test_pg_dsn_reads_value():
    assert pg_dsn(env={"PG_DSN": "postgresql://example"}) == "postgresql://example"


def test_pg_dsn_reads_env_file_and_strips_inline_comment(tmp_path, monkeypatch):
    monkeypatch.delenv("PG_DSN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "PG_DSN = postgresql://nlp:pass@127.0.0.1:5433/nlp_recipes # local db\n",
        encoding="utf-8",
    )

    assert pg_dsn(env_file=env_file) == "postgresql://nlp:pass@127.0.0.1:5433/nlp_recipes"


def test_pg_dsn_explicit_env_does_not_merge_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("PG_DSN=postgresql://from-file\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="PG_DSN"):
        pg_dsn(env={}, env_file=env_file)


def test_embedding_config_defaults_to_qwen3_on_kenari():
    config = embedding_config(
        env={
            "KENARI_API_KEY": "kenari-test",
            "KENARI_BASE_URL": "https://kenari.test/v1/",
        }
    )

    assert isinstance(config, KenariEmbeddingConfig)
    assert config.base_url == "https://kenari.test/v1"
    assert config.endpoint("embeddings") == "https://kenari.test/v1/embeddings"
    assert config.model == "qwen3-embedding-0.6b"
    assert "kenari-test" not in repr(config)
    assert "kenari-test" not in str(config)


def test_embedding_model_can_be_overridden():
    config = embedding_config(
        env={
            "KENARI_API_KEY": "kenari-test",
            "KENARI_BASE_URL": "https://kenari.test/v1",
            "KENARI_EMBEDDING_MODEL": "model-lain",
        }
    )

    assert config.model == "model-lain"


def test_embedding_config_missing_key_names_the_variable():
    with pytest.raises(ConfigError, match="KENARI_API_KEY"):
        embedding_config(env={"KENARI_BASE_URL": "https://kenari.test/v1"})


def test_embedding_config_missing_base_url_never_leaks_the_key():
    with pytest.raises(ConfigError) as excinfo:
        embedding_config(env={"KENARI_API_KEY": "kenari-secret"})

    message = str(excinfo.value)
    assert "KENARI_BASE_URL" in message
    assert "kenari-secret" not in message


def test_embedding_config_reads_env_file_and_strips_inline_comment(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "KENARI_API_KEY = kenari-from-file\n"
        "KENARI_BASE_URL = https://kenari.test/v1 # endpoint embedding\n",
        encoding="utf-8",
    )

    config = embedding_config(env_file=env_file)

    assert config.api_key == "kenari-from-file"
    assert config.base_url == "https://kenari.test/v1"


def test_embedding_config_explicit_env_does_not_merge_the_repo_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "KENARI_API_KEY=kenari-from-file\nKENARI_BASE_URL=https://kenari.test\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        embedding_config(env={}, env_file=env_file)
