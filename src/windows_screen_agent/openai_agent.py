from typing import Any

from openai import OpenAI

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
from windows_screen_agent.routing import openai_model_for_profile
from windows_screen_agent.screen import ScreenSnapshot


class OpenAIPlanner:
    def __init__(self, config: Config, client: Any | None = None):
        self.config = config
        self.client = client or OpenAI(api_key=config.openai_api_key)

    def plan(
        self,
        *,
        screen: ScreenSnapshot,
        note: str,
        history: list[dict],
        profile: str = "careful",
    ) -> tuple[Action, ...]:
        response = self._create(
            model=openai_model_for_profile(self.config, profile),
            input=[
                {
                    "role": "developer",
                    "content": [{"type": "input_text", "text": build_developer_prompt()}],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": build_user_text(
                                note,
                                screen.width,
                                screen.height,
                                history,
                                profile=profile,
                            ),
                        },
                        {"type": "input_image", "image_url": screen.data_url},
                    ],
                },
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "screen_action_plan",
                    "schema": ACTION_PLAN_JSON_SCHEMA,
                    "strict": True,
                }
            },
            reasoning={"effort": "low"},
        )
        return parse_action_plan(response.output_text)

    def answer(
        self,
        *,
        screen: ScreenSnapshot,
        note: str,
        history: list[dict],
        profile: str = "careful",
    ) -> AnswerResult:
        response = self._create(
            model=openai_model_for_profile(self.config, profile),
            input=[
                {
                    "role": "developer",
                    "content": [{"type": "input_text", "text": build_answer_developer_prompt()}],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": build_answer_user_text(
                                note,
                                screen.width,
                                screen.height,
                                profile=profile,
                            ),
                        },
                        {"type": "input_image", "image_url": screen.data_url},
                    ],
                },
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "screen_answer",
                    "schema": ANSWER_JSON_SCHEMA,
                    "strict": True,
                }
            },
            reasoning={"effort": "low"},
        )
        return parse_answer_result(response.output_text)

    def _create(self, **request: Any) -> Any:
        return call_interruptibly(
            lambda: self.client.responses.create(**request),
            should_stop=stop_file_requested(self.config.runtime_dir),
        )
