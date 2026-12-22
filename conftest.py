"""CI-visible pytest progress and a hard cap on a stuck test.

The suite normally takes about eight minutes. GitHub Actions does not
serve in-progress job logs, and pytest only prints a file's progress
line when that file finishes, so a long file (ilo_pxe_prep is about two
and a half minutes) looks like a hang. This conftest:

- line-buffers stdout/stderr so progress leaves the runner promptly
- prints START <nodeid> when a test begins in CI or under -v, flushed
  immediately
- fails any one test after PYTEST_TIMEOUT seconds (default 180). Set
  PYTEST_TIMEOUT to 0 or a negative value to disable the cap. A value
  that is not an integer falls back to 180.
- gives subprocess.run/check_output/check_call a default timeout of
  the same cap, so a child that stops reading stdin or talking to the
  network cannot sit forever

The function-scoped alarm covers the test body and fixtures that set
up after it, not module- or session-scoped fixtures (those are covered
only by the subprocess default). A child started with a bare Popen is
left running after a timeout.

This conftest exports PYTEST_TIMEOUT (default 180) so the cap holds
when the pytest-timeout plugin is installed as well as when it is not.
If the plugin is installed, its timeout is used and the SIGALRM
handler here is not registered.
"""

from __future__ import annotations

import atexit
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# Individual tests in the slowest files finish well under this. The
# ilo_pxe_prep file takes ~2.5 minutes for 22 tests.
DEFAULT_TIMEOUT = 180


def _timeout_from_env(raw: str | None) -> tuple[int | None, bool]:
    """Return (timeout_or_none, overwrite_env).

    Missing values default to 180. Zero or negative disables the cap.
    An empty or unparseable value falls back to 180 and is written back
    so pytest-timeout does not crash on it (it reads PYTEST_TIMEOUT too,
    and float('') is an INTERNALERROR).
    """
    if raw is None:
        return DEFAULT_TIMEOUT, False
    if raw.strip() == "":
        return DEFAULT_TIMEOUT, True
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_TIMEOUT, True
    if value <= 0:
        return None, False
    return value, False


_TIMEOUT_RAW = os.environ.get("PYTEST_TIMEOUT")
TIMEOUT, _FIX_TIMEOUT_ENV = _timeout_from_env(_TIMEOUT_RAW)
if _FIX_TIMEOUT_ENV:
    os.environ["PYTEST_TIMEOUT"] = str(TIMEOUT)
elif TIMEOUT is not None:
    os.environ.setdefault("PYTEST_TIMEOUT", str(TIMEOUT))

_MISSING = object()
_ORIG_RUN = subprocess.run
_ORIG_CHECK_OUTPUT = subprocess.check_output
_ORIG_CHECK_CALL = subprocess.check_call
_PRINT_START = False


def _with_timeout(kwargs: dict) -> dict:
    if TIMEOUT is None:
        return kwargs
    if kwargs.get("timeout", _MISSING) is _MISSING:
        kwargs = dict(kwargs)
        kwargs["timeout"] = TIMEOUT
    return kwargs


def _run(*args, **kwargs):
    return _ORIG_RUN(*args, **_with_timeout(kwargs))


def _check_output(*args, **kwargs):
    return _ORIG_CHECK_OUTPUT(*args, **_with_timeout(kwargs))


def _check_call(*args, **kwargs):
    return _ORIG_CHECK_CALL(*args, **_with_timeout(kwargs))


def pytest_configure(config: pytest.Config) -> None:
    global _PRINT_START
    _PRINT_START = bool(os.environ.get("CI")) or config.getoption("verbose") > 0
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(line_buffering=True)
    subprocess.run = _run
    subprocess.check_output = _check_output
    subprocess.check_call = _check_call
    config._btb_own_timeout = not config.pluginmanager.hasplugin("timeout")
    _give_each_worker_its_own_ansible_tmp(config)


def _give_each_worker_its_own_ansible_tmp(config: pytest.Config) -> None:
    """Under pytest-xdist, give every worker its own Ansible local/remote tmp.

    ansible.cfg sets local_tmp = /tmp/btb-ansible, one directory shared by all
    Ansible processes on the box. Ansible deletes files there on exit, so two
    workers running ansible-playbook at once can delete each other's files
    (seen as a flaky test_refresh_overlay_matches_main_and_is_idempotent and
    test_ipxe_pin_check_rejects_a_bad_url_and_parent_member under -n). The
    environment variables below outrank ansible.cfg. A serial run is left
    alone, and a value the caller already set is kept.
    """
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker:
        return
    base = Path(tempfile.gettempdir()) / f"btb-ansible-xdist-{os.getpid()}-{worker}"
    for key in ("ANSIBLE_LOCAL_TEMP", "ANSIBLE_REMOTE_TEMP"):
        os.environ.setdefault(key, str(base))
    config._btb_xdist_tmp = base
    # pytest_unconfigure is skipped when a worker is stopped early; atexit
    # still runs on a normal interpreter exit (not on SIGKILL).
    atexit.register(shutil.rmtree, base, ignore_errors=True)


def pytest_unconfigure(config: pytest.Config) -> None:
    base = getattr(config, "_btb_xdist_tmp", None)
    if base is not None:
        shutil.rmtree(base, ignore_errors=True)
    subprocess.run = _ORIG_RUN
    subprocess.check_output = _ORIG_CHECK_OUTPUT
    subprocess.check_call = _ORIG_CHECK_CALL


def pytest_runtest_logstart(nodeid: str, location) -> None:
    if not _PRINT_START:
        return
    sys.stderr.write(f"START {nodeid}\n")
    sys.stderr.flush()


@pytest.fixture(autouse=True)
def _btb_test_timeout(request: pytest.FixtureRequest):
    if (
        TIMEOUT is None
        or not getattr(request.config, "_btb_own_timeout", False)
        or os.name == "nt"
    ):
        yield
        return

    def _handle(signum, frame):
        pytest.fail(
            f"{request.node.nodeid} exceeded the {TIMEOUT}s pytest timeout. "
            "A stuck subprocess or network call is the usual cause.",
            pytrace=False,
        )

    previous = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM, _handle)
    signal.alarm(TIMEOUT)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
