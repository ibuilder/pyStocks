"""Version-comparison logic for the update check (no network)."""
from __future__ import annotations

from stockpredict.updates import is_newer, _parse, check_for_update


def test_parse():
    assert _parse("v1.2.3") == (1, 2, 3)
    assert _parse("1.0.0") == (1, 0, 0)
    assert _parse("v2.0.0-rc1") == (2, 0, 0)
    assert _parse("v1.0") == (1, 0)


def test_is_newer():
    assert is_newer("v1.1.0", "1.0.0")
    assert is_newer("v1.0.1", "1.0.0")
    assert is_newer("2.0.0", "1.9.9")
    assert not is_newer("v1.0.0", "1.0.0")
    assert not is_newer("v0.9.0", "1.0.0")
    assert not is_newer("v1.0.0", "1.0.1")


def test_check_disabled(monkeypatch):
    monkeypatch.setenv("STOCKPREDICT_NO_UPDATE_CHECK", "1")
    assert check_for_update("1.0.0") is None
