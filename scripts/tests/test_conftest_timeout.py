"""The root conftest.py reads PYTEST_TIMEOUT and writes back a usable value.

pytest-timeout reads PYTEST_TIMEOUT as well. An empty or non-integer
value must be replaced with the 180s default before that plugin sees
it, or pytest stops with an INTERNALERROR.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFTEST = ROOT / "conftest.py"

_PROBE = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("btb_root_conftest", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(repr(module.TIMEOUT), repr(os.environ.get("PYTEST_TIMEOUT")))
"""


def _load(value: str | None) -> str:
    env = os.environ.copy()
    env.pop("PYTEST_TIMEOUT", None)
    if value is not None:
        env["PYTEST_TIMEOUT"] = value
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, str(CONFTEST)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "180 '180'"),
        ("", "180 '180'"),
        ("   ", "180 '180'"),
        ("bogus", "180 '180'"),
        ("7", "7 '7'"),
        ("0", "None '0'"),
        ("-5", "None '-5'"),
    ],
)
def test_pytest_timeout_env_is_normalised(value: str | None, expected: str) -> None:
    assert _load(value) == expected


@pytest.mark.parametrize("value", ["", "   ", "bogus", "7"])
def test_pytest_starts_with_the_timeout_plugin_for_this_value(tmp_path: Path, value: str) -> None:
    """Run pytest itself with pytest-timeout loaded.

    The unit cases above only read the conftest. This one reproduces the
    INTERNALERROR that an empty PYTEST_TIMEOUT caused. It is skipped when
    the plugin is not installed. GAP: the CI install step does not list
    pytest-timeout (scripts/tests/requirements.txt pins it, but ci.yml
    never installs that file), so this case is skipped in CI today. It
    runs wherever the plugin is present, for example
    `pip install -r scripts/tests/requirements.txt`. Closing the gap needs
    a one-line edit to .github/workflows/ci.yml.
    """
    pytest.importorskip(
        "pytest_timeout",
        reason="GAP: pytest-timeout is not installed, so the plugin start-up path is not exercised",
    )
    (tmp_path / "conftest.py").write_text(CONFTEST.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "test_probe.py").write_text("def test_probe():\n    assert True\n", encoding="utf-8")
    env = os.environ.copy()
    env["PYTEST_TIMEOUT"] = value
    env.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    output = result.stdout + result.stderr
    assert "INTERNALERROR" not in output, output
    assert result.returncode == 0, output
