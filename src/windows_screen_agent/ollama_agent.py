from dataclasses import replace
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from windows_screen_agent.actions import Action, parse_action_plan
from windows_screen_agent.answer_mode import AnswerResult, parse_answer_result
from windows_screen_agent.config import Config
from windows_screen_agent.interrupt import call_interruptibly, stop_file_requested
from windows_screen_agent.prompt import (
    ACTION_PLAN_JSON_SCHEMA,
    ANSWER_JSON_SCHEMA,
    build_answer_developer_prompt,
    build_answer_user_text,
    build_developer_prompt,
    build_user_text,
)
from windows_screen_agent.routing import coordinate_scale_for_model, ollama_model_for_profile
from windows_screen_agent.screen import ScreenSnapshot, normalized_to_image_point


def _screen_image_base64(screen: ScreenSnapshot) -> str:
    prefix = "base64,"
    if prefix in screen.data_url:
        return screen.data_url.split(prefix, 1)[1]
    return screen.data_url


def _ollama_request_error(config: Config, exc: BaseException) -> RuntimeError:
    return RuntimeError(
        "Ollama is not running at "
        f"{config.ollama_base_url}. Start Ollama with `ollama serve`, pull model "
        f"`{config.ollama_model_fast}`, or choose Model > Auto/Codex/OpenAI. "
        f"Original error: {exc}"
    )


class OllamaPlanner:
    def __init__(self, config: Config, opener: Any = urlopen):
        self.config = config
        self.opener = opener

    def plan(
        self,
        *,
        screen: ScreenSnapshot,
        note: str,
        history: list[dict],
        profile: str = "careful",
    ) -> tuple[Action, ...]:
        model = ollama_model_for_profile(self.config, profile)
        scale = coordinate_scale_for_model(model, self.config.coordinate_mode)
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": build_developer_prompt()},
                {
                    "role": "user",
                    "content": build_user_text(
                        note,
                        screen.width,
                        screen.height,
                        history,
                        profile=profile,
                        coordinate_scale=scale,
                    ),
                    "images": [_screen_image_base64(screen)],
                },
            ],
            "stream": False,
            "format": ACTION_PLAN_JSON_SCHEMA,
            "options": {"temperature": 0},
        }
        request = Request(
            f"{self.config.ollama_base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response_payload = self._post(request)

        content = response_payload.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("ollama response did not contain message.content")
        actions = parse_action_plan(content)
        if scale:
            actions = tuple(_normalized_action_to_pixels(action, screen) for action in actions)
        return actions

    def answer(
        self,
        *,
        screen: ScreenSnapshot,
        note: str,
        history: list[dict],
        profile: str = "careful",
    ) -> AnswerResult:
        payload = {
            "model": ollama_model_for_profile(self.config, profile),
            "messages": [
                {"role": "system", "content": build_answer_developer_prompt()},
                {
                    "role": "user",
                    "content": build_answer_user_text(
                        note,
                        screen.width,
                        screen.height,
                        profile=profile,
                    ),
                    "images": [_screen_image_base64(screen)],
                },
            ],
            "stream": False,
            "format": ANSWER_JSON_SCHEMA,
            "options": {"temperature": 0},
        }
        request = Request(
            f"{self.config.ollama_base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response_payload = self._post(request)

        content = response_payload.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("ollama response did not contain message.content")
        return parse_answer_result(content)

    def _post(self, request: Request) -> dict:
        def send() -> dict:
            with self.opener(request, timeout=_request_timeout(self.config)) as response:
                return json.loads(response.read().decode("utf-8"))

        try:
            return call_interruptibly(
                send,
                should_stop=stop_file_requested(self.config.runtime_dir),
            )
        except (HTTPError, URLError, OSError, TimeoutError) as exc:
            raise _ollama_request_error(self.config, exc) from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("ollama returned invalid JSON") from exc


def _normalized_action_to_pixels(action: Action, screen: ScreenSnapshot) -> Action:
    if action.x is None or action.y is None:
        return action
    x, y = normalized_to_image_point(action.x, action.y, width=screen.width, height=screen.height)
    return replace(action, x=x, y=y)


def _request_timeout(config: Config) -> float:
    return min(30.0, max(2.0, float(config.max_runtime_seconds)))
