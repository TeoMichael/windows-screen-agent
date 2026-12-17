import subprocess
import sys
import threading
import time

import pytest

from windows_screen_agent.interrupt import (
    PlannerStopped,
    call_interruptibly,
    run_subprocess_interruptibly,
)


def test_subprocess_runner_returns_output_like_subprocess_run():
    result = run_subprocess_interruptibly(
        [sys.executable, "-c", "print('hello')"],
        should_stop=lambda: False,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "hello"


def test_subprocess_runner_kills_process_when_stop_is_requested():
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    started = time.monotonic()

    with pytest.raises(PlannerStopped):
        run_subprocess_interruptibly(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            should_stop=stop.is_set,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    assert time.monotonic() - started < 5


def test_subprocess_runner_kills_process_on_timeout():
    started = time.monotonic()

    with pytest.raises(subprocess.TimeoutExpired):
        run_subprocess_interruptibly(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            should_stop=lambda: False,
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )

    assert time.monotonic() - started < 5


def test_subprocess_runner_kills_process_it_was_given():
    class HangingProcess:
        def __init__(self, argv, **kwargs):
            self.killed = False
            created.append(self)

        def communicate(self, timeout=None):
            if self.killed:
                return "", ""
            time.sleep(timeout or 0)
            raise subprocess.TimeoutExpired("codex", timeout)

        def kill(self):
            self.killed = True

    created = []

    with pytest.raises(PlannerStopped):
        run_subprocess_interruptibly(
            ["codex"],
            should_stop=lambda: True,
            popen=HangingProcess,
            timeout=60,
            poll_interval=0.01,
        )

    assert created[0].killed


def test_call_interruptibly_returns_result():
    assert call_interruptibly(lambda: 42, should_stop=lambda: False) == 42


def test_call_interruptibly_reraises_errors_from_call():
    def boom():
        raise ValueError("bad")

    with pytest.raises(ValueError, match="bad"):
        call_interruptibly(boom, should_stop=lambda: False)


def test_call_interruptibly_gives_up_when_stop_is_requested():
    release = threading.Event()
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    started = time.monotonic()

    try:
        with pytest.raises(PlannerStopped):
            call_interruptibly(lambda: release.wait(30), should_stop=stop.is_set)
    finally:
        release.set()

    assert time.monotonic() - started < 5
