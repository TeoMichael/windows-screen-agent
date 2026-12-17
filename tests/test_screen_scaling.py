import json
from dataclasses import replace

import pytest
from PIL import Image

from windows_screen_agent.actions import Action
from windows_screen_agent.config import Config, load_config
from windows_screen_agent.ollama_agent import OllamaPlanner
from windows_screen_agent.routing import coordinate_scale_for_model
from windows_screen_agent.runner import Runner
from windows_screen_agent.screen import (
    ScreenSnapshot,
    capture_screen,
    normalized_to_image_point,
    to_screen_point,
)


class FakeScreenshotBackend:
    def __init__(self, width, height):
        self.width = width
        self.height = height

    def screenshot(self):
        return Image.new("RGB", (self.width, self.height), color="white")


def _config(tmp_path, **overrides):
    cfg = Config(
        openai_api_key="",
        model="gpt-5.2",
        runtime_dir=tmp_path,
        max_steps=1,
        max_runtime_seconds=10,
        action_delay_seconds=0.0,
        max_type_chars=100,
        confirm_before_submit=False,
    )
    return replace(cfg, **overrides)


# --- capture --------------------------------------------------------------


def test_capture_downscales_wide_screen_and_keeps_aspect_ratio(tmp_path):
    snapshot = capture_screen(tmp_path, backend=FakeScreenshotBackend(2560, 1440), max_width=1280)

    assert (snapshot.width, snapshot.height) == (1280, 720)
    assert (snapshot.screen_width, snapshot.screen_height) == (2560, 1440)
    with Image.open(snapshot.path) as saved:
        assert saved.size == (1280, 720)


def test_capture_keeps_small_screen_as_is(tmp_path):
    snapshot = capture_screen(tmp_path, backend=FakeScreenshotBackend(1024, 768), max_width=1280)

    assert (snapshot.width, snapshot.height) == (1024, 768)
    assert (snapshot.screen_width, snapshot.screen_height) == (1024, 768)


def test_capture_max_width_zero_disables_downscaling(tmp_path):
    snapshot = capture_screen(tmp_path, backend=FakeScreenshotBackend(2560, 1440), max_width=0)

    assert (snapshot.width, snapshot.height) == (2560, 1440)


def test_snapshot_without_screen_size_means_same_as_image():
    snapshot = ScreenSnapshot(path=None, width=100, height=80, data_url="")

    assert to_screen_point(snapshot, 30, 40) == (30, 40)


# --- coordinate conversion -------------------------------------------------


def test_image_point_is_scaled_up_to_real_screen_pixels():
    snapshot = ScreenSnapshot(
        path=None, width=1280, height=720, data_url="", screen_width=2560, screen_height=1440
    )

    assert to_screen_point(snapshot, 640, 360) == (1280, 720)
    assert to_screen_point(snapshot, 1279, 719) == (2558, 1438)


def test_scaled_point_never_leaves_the_screen():
    snapshot = ScreenSnapshot(
        path=None, width=3, height=3, data_url="", screen_width=10, screen_height=10
    )

    assert to_screen_point(snapshot, 2, 2) == (7, 7)
    assert to_screen_point(snapshot, 3, 3) == (9, 9)


def test_normalized_point_maps_to_image_pixels():
    assert normalized_to_image_point(500, 500, width=1280, height=720) == (640, 360)
    assert normalized_to_image_point(0, 0, width=1280, height=720) == (0, 0)
    assert normalized_to_image_point(1000, 1000, width=1280, height=720) == (1279, 719)


@pytest.mark.parametrize(
    ("model", "setting", "expected"),
    [
        ("qwen3-vl:8b", "auto", 1000),
        ("qwen3-vl:30b-a3b-instruct-q4_K_M", "auto", 1000),
        ("qwen2.5vl:7b", "auto", None),
        ("gpt-5.2", "auto", None),
        ("qwen2.5vl:7b", "norm1000", 1000),
        ("qwen3-vl:8b", "pixel", None),
    ],
)
def test_coordinate_scale_for_model(model, setting, expected):
    assert coordinate_scale_for_model(model, setting) == expected


# --- runner ------------------------------------------------------------------


class OneShotPlanner:
    def __init__(self, action):
        self.action = action

    def plan(self, **kwargs):
        return (self.action,)


class FakeScreen:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    def capture(self):
        return self.snapshot


class RecordingExecutor:
    def __init__(self):
        self.actions = []

    def execute(self, action):
        self.actions.append(action)


def test_runner_clicks_on_real_screen_coordinates(tmp_path):
    snapshot = ScreenSnapshot(
        path=None, width=1280, height=720, data_url="", screen_width=2560, screen_height=1440
    )
    executor = RecordingExecutor()
    runner = Runner(
        config=_config(tmp_path),
        screen=FakeScreen(snapshot),
        planner=OneShotPlanner(Action(action="click", x=100, y=50, button="left")),
        executor=executor,
    )

    runner.run(note="")

    assert [(a.x, a.y) for a in executor.actions] == [(200, 100)]


def test_runner_scales_scroll_point_and_keeps_center_scroll(tmp_path):
    snapshot = ScreenSnapshot(
        path=None, width=1280, height=720, data_url="", screen_width=2560, screen_height=1440
    )
    executor = RecordingExecutor()
    runner = Runner(
        config=_config(tmp_path, max_steps=2),
        screen=FakeScreen(snapshot),
        planner=OneShotPlanner(Action(action="scroll", x=0, y=0, amount=-15)),
        executor=executor,
    )

    runner.run(note="")

    assert (executor.actions[0].x, executor.actions[0].y) == (0, 0)


# --- ollama / qwen3-vl -----------------------------------------------------------


class FakeHTTPResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def _ollama_click_opener(x, y, sent):
    def opener(request, timeout):
        sent.append(json.loads(request.data.decode("utf-8")))
        content = json.dumps(
            {
                "actions": [
                    {
                        "action": "click", "x": x, "y": y, "button": "left", "text": "",
                        "keys": [], "amount": 0, "seconds": 0, "reason": "",
                    }
                ]
            }
        )
        return FakeHTTPResponse({"message": {"content": content}})

    return opener


def _snapshot():
    return ScreenSnapshot(path=None, width=1280, height=720, data_url="data:image/png;base64,abc")


def test_qwen3_vl_normalized_click_becomes_image_pixels(tmp_path):
    sent = []
    planner = OllamaPlanner(
        config=_config(tmp_path, ollama_model_fast="qwen3-vl:8b"),
        opener=_ollama_click_opener(500, 250, sent),
    )

    actions = planner.plan(screen=_snapshot(), note="", history=[], profile="fast")

    assert (actions[0].x, actions[0].y) == (640, 180)
    assert "0-1000" in sent[0]["messages"][1]["content"]


def test_qwen25_vl_pixel_click_is_left_alone(tmp_path):
    sent = []
    planner = OllamaPlanner(
        config=_config(tmp_path, ollama_model_fast="qwen2.5vl:7b"),
        opener=_ollama_click_opener(500, 250, sent),
    )

    actions = planner.plan(screen=_snapshot(), note="", history=[], profile="fast")

    assert (actions[0].x, actions[0].y) == (500, 250)
    assert "0-1000" not in sent[0]["messages"][1]["content"]


def test_coordinate_setting_can_force_pixels(tmp_path):
    planner = OllamaPlanner(
        config=_config(tmp_path, ollama_model_fast="qwen3-vl:8b", coordinate_mode="pixel"),
        opener=_ollama_click_opener(500, 250, []),
    )

    actions = planner.plan(screen=_snapshot(), note="", history=[], profile="fast")

    assert (actions[0].x, actions[0].y) == (500, 250)


# --- config defaults ------------------------------------------------------------


def test_defaults_use_qwen3_vl_and_1280_screenshots(monkeypatch):
    for name in (
        "OLLAMA_MODEL", "OLLAMA_MODEL_FAST", "OLLAMA_MODEL_CAREFUL",
        "WSA_SCREENSHOT_MAX_WIDTH", "WSA_COORDINATES", "WSA_PLANNER",
    ):
        monkeypatch.delenv(name, raising=False)

    cfg = load_config()

    assert cfg.ollama_model_fast == "qwen3-vl:8b"
    assert cfg.ollama_model_careful == "qwen3-vl:8b"
    assert cfg.screenshot_max_width == 1280
    assert cfg.coordinate_mode == "auto"


def test_coordinate_setting_is_validated(monkeypatch):
    monkeypatch.setenv("WSA_COORDINATES", "inches")

    with pytest.raises(ValueError, match="WSA_COORDINATES"):
        load_config()
