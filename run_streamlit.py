"""Start the Streamlit app with the repo `.env` loaded into `os.environ`.

`streamlit run ui/app.py` never reads the `.env` file into the process
environment, so `rag.retrieve`'s startup warm-up (which reads `os.getenv`) stayed
off on the real path even though `.env` set the flag. This launcher fills the
gap in one place: import nothing from `rag.retrieve`, fill the environment, then
exec Streamlit as a child process. Stdlib only, no dependency added.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WARMUP_FLAG = "PROJECT_NLP_WARM_EMBEDDINGS"
DEFAULT_WARMUP = "1"


def apply_environment(env_file: str | Path | None = None) -> str:
    """Merge `.env` into `os.environ` with the process environment winning.

    Imported inside the function on purpose: `rag.config` is cheap, but keeping
    every `rag` import out of module scope means nothing can touch retrieval
    before the environment is filled. Returns the flag's final value.
    """
    from rag.config import ENV_FILE, read_env_file

    path = ENV_FILE if env_file is None else env_file
    for name, value in read_env_file(path).items():
        os.environ.setdefault(name, value)
    os.environ.setdefault(WARMUP_FLAG, DEFAULT_WARMUP)
    return os.environ[WARMUP_FLAG].strip()


def build_command(extra_args: list[str] | None = None) -> list[str]:
    """Build the Streamlit command line, rooted at this file's directory."""
    return [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ROOT / "ui" / "app.py"),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        "8501",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
        *(extra_args or []),
    ]


def main() -> int:
    apply_environment()
    return subprocess.run(build_command(sys.argv[1:]), cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
