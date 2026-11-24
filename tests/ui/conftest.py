"""Fixtures for the UI tests. Nothing here needs a database, network or API key."""

from __future__ import annotations

import pytest

from support import Recorder, pass_answer


@pytest.fixture
def recorder():
    return Recorder(pass_answer())
