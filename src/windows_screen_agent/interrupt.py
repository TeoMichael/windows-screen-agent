"""Let a stop request interrupt a planner call that is still running."""

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

DEFAULT_POLL_INTERVAL = 0.2
MAX_PLANNER_CALL_SECONDS = 120.0


class PlannerStopped(Exception):
    """Raised when the user asks to stop while a planner call is running."""


def stop_file_requested(runtime_dir: Path) -> Callable[[], bool]:
    stop_file = Path(runtime_dir) / "stop"
    return stop_file.exists


def planner_call_timeout(max_runtime_seconds: float) -> int:
    """Timeout for one planner call: at least 30 s, at most MAX_PLANNER_CALL_SECONDS."""
    return int(min(MAX_PLANNER_CALL_SECONDS, max(30.0, float(max_runtime_seconds))))


def run_subprocess_interruptibly(
    argv: list[str],
    *,
    should_stop: Callable[[], bool],
    timeout: float | None = None,
    capture_output: bool = False,
    text: bool = False,
    check: bool = False,
    popen: Any = subprocess.Popen,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    **popen_kwargs: Any,
) -> subprocess.CompletedProcess:
    """Like subprocess.run, but kills the process as soon as should_stop() is true."""
    if capture_output:
        popen_kwargs.setdefault("stdout", subprocess.PIPE)
        popen_kwargs.setdefault("stderr", subprocess.PIPE)
    process = popen(argv, text=text, **popen_kwargs)

    waited = 0.0
    while True:
        if should_stop():
            _kill(process)
            raise PlannerStopped()
        if timeout is not None and waited >= timeout:
            _kill(process)
            raise subprocess.TimeoutExpired(argv, timeout)
        try:
            stdout, stderr = process.communicate(timeout=poll_interval)
            break
        except subprocess.TimeoutExpired:
            waited += poll_interval

    result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result


def _kill(process: Any) -> None:
    process.kill()
    try:
        process.communicate(timeout=5)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        pass


def call_interruptibly(
    fn: Callable[[], T],
    *,
    should_stop: Callable[[], bool],
    poll_interval: float = DEFAULT_POLL_INTERVAL,
) -> T:
    """Run fn in a worker thread and stop waiting for it when should_stop() is true.

    A blocking HTTP call cannot be cancelled from another thread, so on stop the
    worker is abandoned: it is a daemon thread and ends when its own timeout fires.
    """
    outcome: dict[str, Any] = {}
    done = threading.Event()

    def worker() -> None:
        try:
            outcome["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller below
            outcome["error"] = exc
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True).start()
    while not done.wait(poll_interval):
        if should_stop():
            raise PlannerStopped()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]
