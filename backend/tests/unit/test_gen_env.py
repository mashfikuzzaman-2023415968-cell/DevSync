"""`make env` on a `.env` that already exists (D336): only missing Judge0 secrets are added."""

from __future__ import annotations

import pytest

from scripts.gen_env import ADDED_LATER, add_missing

pytestmark = pytest.mark.unit
OLD = "# comment\nSECRET_KEY=keep=me\nJUDGE0_URL=fake://judge0\nJUDGE0_AUTH_TOKEN=\n"


def test_missing_and_empty_secrets_are_added_and_nothing_else_changes() -> None:
    text, added = add_missing(OLD)
    assert added == list(ADDED_LATER)
    values = dict(line.split("=", 1) for line in text.splitlines()[1:])
    assert values["SECRET_KEY"] == "keep=me"
    assert values["JUDGE0_URL"] == "fake://judge0"
    generated = [values[name] for name in ADDED_LATER]
    assert all(len(v) == 48 for v in generated)
    assert len(set(generated)) == len(ADDED_LATER)
    assert text.splitlines()[:3] == OLD.splitlines()[:3]
    assert text.count("JUDGE0_AUTH_TOKEN=") == 1


def test_a_second_run_changes_nothing() -> None:
    text, _ = add_missing(OLD)
    assert add_missing(text) == (text, [])


def test_a_secret_that_is_set_is_kept() -> None:
    text, added = add_missing("JUDGE0_AUTH_TOKEN=mine\n")
    assert "JUDGE0_AUTH_TOKEN=mine\n" in text
    assert "JUDGE0_AUTH_TOKEN" not in added
