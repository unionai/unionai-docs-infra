#!/usr/bin/env python3
"""A plugin can name the Python its venv is built with.

flyteplugins-agents-hermes needs Python 3.14 from 2.16.0 on. Built on the default
3.12, uv installed 2.15.0 instead of failing, and the daily regen rewrote the same
stale pages and reported success (DOCP-153).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import api_plugin_venv_setup as setup  # noqa: E402

CONFIG = {
    "plugins": [
        {"name": "spark", "package": "flyteplugins-spark"},
        {"name": "agents-hermes", "package": "flyteplugins-agents-hermes", "python": "3.14"},
    ]
}


@pytest.fixture
def venv_python(monkeypatch, tmp_path):
    """Run main() for one plugin and return the --python that `uv venv` was given."""

    def run(name):
        calls = []
        monkeypatch.setattr(setup, "load_config", lambda: CONFIG)
        monkeypatch.setattr(setup.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
        monkeypatch.setattr(
            sys, "argv", ["setup", "--name", name, "--venv-dir", str(tmp_path / "venv")]
        )
        setup.main()
        venv = next(c for c in calls if c[:2] == ["uv", "venv"])
        return venv[venv.index("--python") + 1]

    return run


def test_plugin_uses_its_own_python(venv_python):
    assert venv_python("agents-hermes") == "3.14"


def test_plugin_without_one_uses_the_default(venv_python):
    assert venv_python("spark") == setup.DEFAULT_PYTHON


def test_unknown_plugin_is_an_error(venv_python):
    with pytest.raises(ValueError, match="nope"):
        venv_python("nope")
