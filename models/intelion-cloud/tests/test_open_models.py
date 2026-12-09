import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from arkady_plugin.entities.model import AIModelEntity, FetchFrom, ModelType
from arkady_plugin.entities.model.message import (
    SystemPromptMessage,
    UserPromptMessage,
)
from arkady_plugin.interfaces.model.ai_model import AIModel
from arkady_plugin.interfaces.model.large_language_model import LargeLanguageModel

import models.llm.llm as llm_module
from models.llm import openai_backend
from models.llm.llm import AnthropicLargeLanguageModel

LLM_DIR = Path(__file__).resolve().parents[1] / "models" / "llm"
CREDS = {"anthropic_api_key": "ic-test", "anthropic_api_url": "https://int.aiapi.intelion.cloud/anthropic"}


def load_schemas():
    schemas = []
    for path in sorted(LLM_DIR.glob("*.yaml")):
        if path.name == "_position.yaml":
            continue
        data = yaml.safe_load(path.read_text())
        data["fetch_from"] = FetchFrom.PREDEFINED_MODEL
        schemas.append(AIModelEntity.model_validate(data))
    return schemas


class FakeResponse:
    status_code = 200
    encoding = "utf-8"

    def json(self):
        return {
            "id": "x",
            "model": "qwen3.8-27b",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "391"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        }


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://int.aiapi.intelion.cloud/anthropic", "https://int.aiapi.intelion.cloud/v1"),
        ("https://rus.aiapi.intelion.cloud/anthropic/", "https://rus.aiapi.intelion.cloud/v1"),
        ("https://aiapi.intelion.cloud/anthropic", "https://aiapi.intelion.cloud/v1"),
        ("https://int.aiapi.intelion.cloud/v1", "https://int.aiapi.intelion.cloud/v1"),
        ("", "https://int.aiapi.intelion.cloud/v1"),
    ],
)
def test_openai_endpoint_is_derived_from_the_anthropic_url(url, expected):
    assert openai_backend.openai_endpoint({"anthropic_api_url": url}) == expected


def test_enable_thinking_goes_to_chat_template_kwargs():
    params = openai_backend.translate_parameters({"enable_thinking": False, "max_tokens": 10})
    assert params == {"chat_template_kwargs": {"enable_thinking": False}, "max_tokens": 10}


def test_reasoning_effort_passes_through():
    assert openai_backend.translate_parameters({"reasoning_effort": "high"}) == {"reasoning_effort": "high"}


def test_only_one_llm_class_is_registered_from_llm_py():
    # Загрузчик SDK берёт все подклассы AIModel из пространства имён llm.py;
    # второй LLM-класс подменил бы основной.
    classes = [
        x for x in vars(llm_module).values()
        if isinstance(x, type) and issubclass(x, AIModel) and x not in (AIModel, LargeLanguageModel)
    ]
    assert classes == [AnthropicLargeLanguageModel]


def test_open_model_request_goes_to_openai_endpoint():
    sent = {}

    def fake_post(url, **kwargs):
        sent["url"] = url
        sent["headers"] = kwargs["headers"]
        sent["body"] = json.loads(kwargs["data"])
        return FakeResponse()

    model = AnthropicLargeLanguageModel(model_schemas=load_schemas())
    with patch("requests.post", side_effect=fake_post), \
            patch.object(AnthropicLargeLanguageModel, "_chat_generate") as anthropic_path:
        result = model._invoke(
            model="qwen3.8-27b",
            credentials=CREDS,
            prompt_messages=[
                SystemPromptMessage(content="first"),
                UserPromptMessage(content="17*23?"),
                SystemPromptMessage(content="later"),
            ],
            model_parameters={"enable_thinking": False, "max_tokens": 100},
            stream=False,
        )

    anthropic_path.assert_not_called()
    assert sent["url"] == "https://int.aiapi.intelion.cloud/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer ic-test"
    assert sent["body"]["model"] == "qwen3.8-27b"
    assert sent["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert [m["role"] for m in sent["body"]["messages"]] == ["system", "user"]
    assert sent["body"]["messages"][0]["content"] == "first\n\nlater"
    assert result.message.content == "391"


def test_claude_request_stays_on_anthropic_path():
    model = AnthropicLargeLanguageModel(model_schemas=load_schemas())
    with patch.object(AnthropicLargeLanguageModel, "_chat_generate", return_value="anthropic") as anthropic_path, \
            patch("requests.post") as post:
        result = model._invoke(
            model="claude-sonnet-4-6",
            credentials=CREDS,
            prompt_messages=[UserPromptMessage(content="hi")],
            model_parameters={},
            stream=False,
        )
    assert result == "anthropic"
    anthropic_path.assert_called_once()
    post.assert_not_called()


def test_hoist_leaves_a_single_leading_system_message_untouched():
    messages = [SystemPromptMessage(content="a"), UserPromptMessage(content="b")]
    assert openai_backend.hoist_system_messages(messages) is messages


def test_custom_open_model_gets_a_tool_capable_schema():
    schema = AnthropicLargeLanguageModel().get_customizable_model_schema("some-new-model", CREDS)
    assert schema.model == "some-new-model"
    assert "tool-call" in [f.value for f in schema.features]


def test_catalog_matches_position_list_and_is_valid():
    schemas = load_schemas()
    ids = {s.model for s in schemas}
    position = yaml.safe_load((LLM_DIR / "_position.yaml").read_text())
    assert set(position) == ids
    assert len(ids) == 15
    assert all(s.model_type == ModelType.LLM for s in schemas)
    assert all(s.pricing and s.pricing.currency == "RUB" for s in schemas)


def test_vision_flag_matches_live_test():
    vision = {s.model for s in load_schemas() if "vision" in [f.value for f in (s.features or [])]}
    claude = {m for m in vision if m.startswith("claude")}
    assert vision - claude == openai_backend.VISION_MODELS

