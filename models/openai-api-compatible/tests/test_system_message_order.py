import json

from arkady_plugin.entities.model.message import (
    AssistantPromptMessage,
    PromptMessageRole,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)

from models.llm.llm import OpenAILargeLanguageModel

hoist = OpenAILargeLanguageModel._hoist_system_messages


def roles(messages):
    return [m.role for m in messages]


def test_single_leading_system_message_is_left_untouched():
    messages = [SystemPromptMessage(content="rules"), UserPromptMessage(content="hi")]
    assert hoist(messages) is messages


def test_no_system_message_is_left_untouched():
    messages = [UserPromptMessage(content="hi")]
    assert hoist(messages) is messages


def test_mid_conversation_system_message_is_merged_into_the_first():
    # Shape the multi-step agent produces: instructions arrive after a tool round.
    messages = [
        SystemPromptMessage(content="You are a methodologist."),
        UserPromptMessage(content="Write the chapter."),
        AssistantPromptMessage(content="", tool_calls=[]),
        ToolPromptMessage(content="search result", tool_call_id="call_1"),
        SystemPromptMessage(content="Previous node outputs: ..."),
    ]
    result = hoist(messages)

    assert roles(result) == [
        PromptMessageRole.SYSTEM,
        PromptMessageRole.USER,
        PromptMessageRole.ASSISTANT,
        PromptMessageRole.TOOL,
    ]
    assert result[0].content == "You are a methodologist.\n\nPrevious node outputs: ..."
    assert result[1:] == messages[1:4]


def test_two_leading_system_messages_are_merged():
    # Qwen3's template rejects a second system message even right after the first.
    messages = [
        SystemPromptMessage(content="a"),
        SystemPromptMessage(content="b"),
        UserPromptMessage(content="hi"),
    ]
    result = hoist(messages)
    assert roles(result) == [PromptMessageRole.SYSTEM, PromptMessageRole.USER]
    assert result[0].content == "a\n\nb"


def test_system_message_that_is_not_first_moves_to_the_front():
    messages = [UserPromptMessage(content="hi"), SystemPromptMessage(content="rules")]
    result = hoist(messages)
    assert roles(result) == [PromptMessageRole.SYSTEM, PromptMessageRole.USER]
    assert result[0].content == "rules"


def test_list_content_and_blank_system_messages():
    messages = [
        SystemPromptMessage(content=[TextPromptMessageContent(data="from list")]),
        UserPromptMessage(content="hi"),
        SystemPromptMessage(content="   "),
    ]
    result = hoist(messages)
    assert roles(result) == [PromptMessageRole.SYSTEM, PromptMessageRole.USER]
    assert result[0].content == "from list"


def test_request_body_sent_to_server_has_one_leading_system_message(monkeypatch):
    sent = {}

    class FakeResponse:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            return {
                "id": "x",
                "model": "m",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }

    def fake_post(url, **kwargs):
        # The SDK posts the body pre-serialized as data=..., not json=...
        sent["body"] = kwargs.get("json") or json.loads(kwargs["data"])
        return FakeResponse()

    monkeypatch.setattr("requests.post", fake_post)
    model = OpenAILargeLanguageModel(model_schemas=[])
    model._invoke(
        model="qwen",
        credentials={"endpoint_url": "http://vllm/v1", "mode": "chat"},
        prompt_messages=[
            SystemPromptMessage(content="first"),
            UserPromptMessage(content="hi"),
            SystemPromptMessage(content="later"),
        ],
        model_parameters={},
        stream=False,
    )

    sent_roles = [m["role"] for m in sent["body"]["messages"]]
    assert sent_roles == ["system", "user"]
    assert sent["body"]["messages"][0]["content"] == "first\n\nlater"
