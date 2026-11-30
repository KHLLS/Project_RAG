"""Contract tests for `run_streamlit.py`, the launcher that loads `.env` first.

Nothing here starts Streamlit, opens a socket, reads the real `.env`, or reaches
the database. The two seams under test are the environment merge and the
command list; `subprocess.run` is stubbed where `main()` is exercised.
"""

import os
import sys
from pathlib import Path

import pytest

import run_streamlit

ROOT = Path(run_streamlit.__file__).resolve().parent
FLAG = "PROJECT_NLP_WARM_EMBEDDINGS"
MARKER = "PROJECT_NLP_TEST_MARKER"
ISOLATED_NAMES = (FLAG, MARKER)
CREDENTIAL_MARKERS = ("api_key", "token", "password", "dsn", "secret", "opencode")

ABSENT = object()


def _snapshot_env(names=ISOLATED_NAMES):
    """Record each name's current value; `ABSENT` means the key is missing."""
    return {name: os.environ.get(name, ABSENT) for name in names}


def _restore_env(snapshot):
    """Put the process environment back exactly as the snapshot recorded it."""
    for name, value in snapshot.items():
        if value is ABSENT:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(autouse=True)
def isolated_env():
    """Clear the flag and marker, then restore the real process environment.

    `apply_environment()` writes through `os.environ.setdefault`, which
    `monkeypatch` cannot see: a key that was absent before the test would
    otherwise keep the value the test wrote. The snapshot/restore pair closes
    that leak, deleting keys that were absent and putting back the old values.
    """
    snapshot = _snapshot_env()
    for name in ISOLATED_NAMES:
        os.environ.pop(name, None)
    yield
    _restore_env(snapshot)


def test_example_env_advertises_only_the_warmup_flag():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert f"{FLAG}=1" in text
    lowered = text.lower()
    assert [word for word in CREDENTIAL_MARKERS if word in lowered] == []


def test_isolation_teardown_removes_a_flag_the_setup_wrote(tmp_path):
    """`apply_environment()` writes via `setdefault`, so teardown must undo it."""
    env_file = tmp_path / ".env"
    env_file.write_text(f"{FLAG}=1\n", encoding="utf-8")
    os.environ.pop(FLAG, None)
    snapshot = _snapshot_env()

    try:
        assert run_streamlit.apply_environment(env_file) == "1"
        assert os.environ[FLAG] == "1"
    finally:
        _restore_env(snapshot)

    assert FLAG not in os.environ


def test_apply_environment_reads_the_flag_from_the_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# contoh\nPROJECT_NLP_WARM_EMBEDDINGS=1\n", encoding="utf-8")

    assert run_streamlit.apply_environment(env_file) == "1"
    assert os.environ[FLAG] == "1"


def test_apply_environment_defaults_the_flag_when_file_is_silent(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("PROJECT_NLP_TEST_MARKER=dari-file\n", encoding="utf-8")

    assert run_streamlit.apply_environment(env_file) == "1"
    assert os.environ["PROJECT_NLP_TEST_MARKER"] == "dari-file"


def test_process_environment_wins_over_the_file(monkeypatch, tmp_path):
    monkeypatch.setenv(FLAG, "0")
    monkeypatch.setenv("PROJECT_NLP_TEST_MARKER", "dari-proses")
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"{FLAG}=1\nPROJECT_NLP_TEST_MARKER=dari-file\n", encoding="utf-8"
    )

    assert run_streamlit.apply_environment(env_file) == "0"
    assert os.environ["PROJECT_NLP_TEST_MARKER"] == "dari-proses"


def test_apply_environment_tolerates_a_missing_file(tmp_path):
    assert run_streamlit.apply_environment(tmp_path / "tidak-ada.env") == "1"


def test_apply_environment_does_not_import_retrieve(tmp_path, monkeypatch):
    """Retrieval reads the flag at import time, so it must load after the env."""
    monkeypatch.delitem(sys.modules, "rag.retrieve", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"{FLAG}=1\n", encoding="utf-8")

    run_streamlit.apply_environment(env_file)

    assert "rag.retrieve" not in sys.modules


def test_build_command_runs_the_app_headless_on_8501():
    command = run_streamlit.build_command()
    app = Path(command[4])

    assert command[0] == sys.executable
    assert command[1:4] == ["-m", "streamlit", "run"]
    assert app.is_absolute() and app.parent == ROOT / "ui" and app.name == "app.py"
    assert command[command.index("--server.address") + 1] == "127.0.0.1"
    assert command[command.index("--server.port") + 1] == "8501"
    assert command[command.index("--server.headless") + 1] == "true"
    assert command[command.index("--browser.gatherUsageStats") + 1] == "false"


def test_build_command_appends_extra_args_last():
    command = run_streamlit.build_command(["--logger.level", "info"])

    assert command[-2:] == ["--logger.level", "info"]
    assert command == run_streamlit.build_command() + ["--logger.level", "info"]


def test_main_applies_the_environment_then_runs_streamlit(monkeypatch, tmp_path):
    calls = []
    env_file = tmp_path / ".env"
    env_file.write_text(f"{FLAG}=1\n", encoding="utf-8")

    class Done:
        returncode = 3

    def fake_run(command, cwd, **kwargs):
        calls.append(("run", command, cwd))
        assert os.environ.get(FLAG) == "1"
        assert "env" not in kwargs
        return Done()

    real_apply = run_streamlit.apply_environment

    def recording_apply():
        calls.append("env")
        return real_apply()

    monkeypatch.setattr("rag.config.ENV_FILE", env_file)
    monkeypatch.setattr(sys, "argv", ["run_streamlit.py", "--server.port", "8600"])
    monkeypatch.setattr(run_streamlit, "apply_environment", recording_apply)
    monkeypatch.setattr(run_streamlit.subprocess, "run", fake_run)

    assert run_streamlit.main() == 3
    assert calls[0] == "env"
    kind, command, cwd = calls[1]
    assert kind == "run" and cwd == ROOT
    assert command == run_streamlit.build_command(["--server.port", "8600"])
