"""Fixtures for the UI tests. Nothing here needs a database, network or API key."""

from __future__ import annotations

import os

import pytest

from support import Recorder, pass_answer

# The app writes its approved answer one segment at a time. Tests exercise the
# same frame builder and state transitions without paying ~2 s of wall clock.
os.environ.setdefault("PROJECT_NLP_STREAM_DELAY_MS", "0")


@pytest.fixture
def recorder():
    return Recorder(pass_answer())
