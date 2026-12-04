"""Every test gets a temporary data folder and Codex home, so no test reads or writes the real ones."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def temporary_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
