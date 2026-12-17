import subprocess
import threading
import time
from dataclasses import replace

import pytest

from windows_screen_agent.actions import Action
from windows_screen_agent.answer_mode import run_answer_once
from windows_screen_agent.codex_agent import CodexPlanner
from windows_screen_agent.config import Config
from windows_screen_agent.interrupt import PlannerStopped
from windows_screen_agent.ollama_agent import OllamaPlanner
from windows_screen_agent.openai_agent import OpenAIPlanner
from windows_screen_agent.planners import AutoPlanner
from windows_screen_agent.runner import Runner
from windows_screen_agent.screen import ScreenSnapshot


def _config(tmp_path, **overrides):
    cfg = Config(
        openai_api_key="sk-test",
        model="gpt-5.2",
        runtime_dir=tmp_path,
        max_steps=3,
        max_runtime_seconds=10,
        action_delay_seconds=0.0,
        max_type_chars=100,
        confirm_before_submit=False,
    )
    return replace(cfg, **overrides)


def _screen(tmp_path):
    return ScreenSnapshot(
        path=tmp_path / "screen.png",
        width=100,
        height=80,
        data_url="data:image/png;base64,abc",
    )


def _request_stop(tmp_path):
    (tmp_path / "stop").write_text("stop", encoding="utf-8")


class FakeScreen:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path

    def capture(self):
        return _screen(self.tmp_path)


class FakeExecutor:
    def __init__(self):
        self.actions = []

    def execute(self, action):
        self.actions.append(action.action)


STARTED_PROCESSES = []


class HangingProcess:
    def __init__(self, argv, **kwargs):
        self.killed = False
        STARTED_PROCESSES.append(self)

    def communicate(self, timeout=None):
        if self.killed:
            return "", ""
        time.sleep(timeout or 0)
        raise subprocess.TimeoutExpired("codex", timeout)

    def kill(self):
        self.killed = True


def test_codex_planner_kills_codex_when_stop_file_appears(tmp_path):
    STARTED_PROCESSES.clear()
    planner = CodexPlanner(config=_config(tmp_path), popen=HangingProcess)
    threading.Timer(0.2, _request_stop, args=(tmp_path,)).start()
    started = time.monotonic()

    with pytest.raises(PlannerStopped):
        planner.plan(screen=_screen(tmp_path), note="", history=[], profile="fast")

    assert time.monotonic() - started < 5
    assert STARTED_PROCESSES[0].killed


def test_codex_answer_also_stops(tmp_path):
    STARTED_PROCESSES.clear()
    _request_stop(tmp_path)
    planner = CodexPlanner(config=_config(tmp_path), popen=HangingProcess)

    with pytest.raises(PlannerStopped):
        planner.answer(screen=_screen(tmp_path), note="", history=[], profile="fast")

    assert STARTED_PROCESSES[0].killed


def test_codex_call_timeout_is_capped_instead_of_whole_run_budget(tmp_path):
    seen = []

    def fake_runner(argv, **kwargs):
        seen.append(kwargs["timeout"])

        class Result:
            returncode = 0
            stdout = '{"actions":[{"action":"done","reason":"ok"}]}'
            stderr = ""

        return Result()

    planner = CodexPlanner(
        config=_config(tmp_path, max_runtime_seconds=900.0),
        command_runner=fake_runner,
    )

    planner.plan(screen=_screen(tmp_path), note="", history=[], profile="fast")

    assert seen == [120]


def test_ollama_planner_stops_while_waiting_for_response(tmp_path):
    release = threading.Event()

    def hanging_opener(request, timeout):
        release.wait(30)
        raise AssertionError("request should have been abandoned")

    planner = OllamaPlanner(config=_config(tmp_path), opener=hanging_opener)
    threading.Timer(0.2, _request_stop, args=(tmp_path,)).start()
    started = time.monotonic()

    try:
        with pytest.raises(PlannerStopped):
            planner.plan(screen=_screen(tmp_path), note="", history=[], profile="fast")
    finally:
        release.set()

    assert time.monotonic() - started < 5


def test_openai_planner_stops_while_waiting_for_response(tmp_path):
    release = threading.Event()

    class HangingResponses:
        def create(self, **kwargs):
            release.wait(30)
            raise AssertionError("request should have been abandoned")

    class HangingClient:
        responses = HangingResponses()

    planner = OpenAIPlanner(config=_config(tmp_path), client=HangingClient())
    threading.Timer(0.2, _request_stop, args=(tmp_path,)).start()
    started = time.monotonic()

    try:
        with pytest.raises(PlannerStopped):
            planner.plan(screen=_screen(tmp_path), note="", history=[], profile="fast")
    finally:
        release.set()

    assert time.monotonic() - started < 5


def test_auto_planner_does_not_fall_back_after_stop():
    calls = []

    class StoppedPlanner:
        def plan(self, **kwargs):
            calls.append("stopped")
            raise PlannerStopped()

    class NextPlanner:
        def plan(self, **kwargs):
            calls.append("next")
            return (Action(action="done"),)

    planner = AutoPlanner([("first", StoppedPlanner()), ("second", NextPlanner())])

    with pytest.raises(PlannerStopped):
        planner.plan(screen=None, note="", history=[], profile="fast")

    assert calls == ["stopped"]


def test_runner_reports_stopped_when_planner_is_stopped(tmp_path):
    class StoppedPlanner:
        def plan(self, **kwargs):
            raise PlannerStopped()

    executor = FakeExecutor()
    runner = Runner(
        config=_config(tmp_path),
        screen=FakeScreen(tmp_path),
        planner=StoppedPlanner(),
        executor=executor,
    )

    result = runner.run(note="")

    assert result.reason == "stopped"
    assert (tmp_path / "status.txt").read_text(encoding="utf-8") == "stopped"
    assert executor.actions == []


def test_runner_skips_planned_actions_when_stop_arrives_during_planning(tmp_path):
    class PlannerThatSeesStop:
        def plan(self, **kwargs):
            _request_stop(tmp_path)
            return (Action(action="click", x=1, y=2, button="left"),)

    executor = FakeExecutor()
    runner = Runner(
        config=_config(tmp_path),
        screen=FakeScreen(tmp_path),
        planner=PlannerThatSeesStop(),
        executor=executor,
    )

    result = runner.run(note="")

    assert result.reason == "stopped"
    assert executor.actions == []


def test_answer_mode_writes_stopped_status_and_copies_nothing(tmp_path):
    class StoppedPlanner:
        def answer(self, **kwargs):
            raise PlannerStopped()

    copied = []

    with pytest.raises(PlannerStopped):
        run_answer_once(
            config=_config(tmp_path),
            screen=FakeScreen(tmp_path),
            planner=StoppedPlanner(),
            clipboard_writer=copied.append,
        )

    assert copied == []
    assert (tmp_path / "status.txt").read_text(encoding="utf-8") == "stopped"
