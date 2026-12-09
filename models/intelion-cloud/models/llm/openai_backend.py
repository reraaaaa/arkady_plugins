"""OpenAI-совместимая ветка плагина: все модели Intelion, кроме Claude.

Intelion отдаёт Claude по протоколу Anthropic (`…/anthropic/v1/messages`), а
открытые модели (Qwen, GPT-OSS, Devstral, MiniMax, Nemotron) — только по
OpenAI-протоколу (`…/v1/chat/completions`, `Authorization: Bearer`). Ключ один
и тот же, поэтому пользователь вводит его один раз, а адрес OpenAI-ветки
выводится из того же поля API URL.

Модуль НЕ указан в `model_sources` манифеста и импортируется в llm.py как
модуль (а не класс): загрузчик SDK регистрирует каждый подкласс AIModel,
найденный в пространстве имён llm.py, и второй LLM-класс там подменил бы
основной.
"""

from collections.abc import Generator, Mapping
from decimal import Decimal
from typing import Any

from arkady_plugin.entities.model import (
    AIModelEntity,
    FetchFrom,
    I18nObject,
    ModelFeature,
    ModelPropertyKey,
    ModelType,
    ParameterRule,
    ParameterType,
    PriceConfig,
)
from arkady_plugin.entities.model.llm import LLMMode, LLMResult
from arkady_plugin.entities.model.message import (
    PromptMessage,
    PromptMessageContentType,
    PromptMessageRole,
    PromptMessageTool,
    SystemPromptMessage,
)
from arkady_plugin.interfaces.model.openai_compatible.llm import (
    OAICompatLargeLanguageModel,
)

DEFAULT_API_URL = "https://int.aiapi.intelion.cloud/anthropic"
ANTHROPIC_SUFFIX = "/anthropic"

# Модели, у которых живой тест (2026-12-09) подтвердил разбор картинок.
# Остальные либо отвечали 400 "rejected upstream", либо игнорировали картинку.
VISION_MODELS = frozenset({"qwen3.6-35b-a3b", "qwen3.8-27b"})


def is_claude(model: str) -> bool:
    return model.startswith("claude")


def openai_endpoint(credentials: Mapping[str, Any]) -> str:
    """`https://int.aiapi.intelion.cloud/anthropic` → `https://int.aiapi.intelion.cloud/v1`."""
    url = (credentials.get("anthropic_api_url") or DEFAULT_API_URL).strip().rstrip("/")
    url = url.removesuffix(ANTHROPIC_SUFFIX)
    if not url.endswith("/v1"):
        url += "/v1"
    return url


def openai_credentials(model: str, credentials: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "endpoint_url": openai_endpoint(credentials),
        "api_key": credentials.get("anthropic_api_key", ""),
        "mode": LLMMode.CHAT.value,
        # Все открытые модели Intelion прошли живой тест на tool_calls,
        # в том числе в стриме.
        "function_calling_type": "tool_call",
        "stream_function_calling": "supported",
        "vision_support": "support" if model in VISION_MODELS else "no_support",
    }


def system_text(message: PromptMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    if isinstance(message.content, list):
        return "\n".join(c.data for c in message.content if c.type == PromptMessageContentType.TEXT)
    return ""


def hoist_system_messages(prompt_messages: list[PromptMessage]) -> list[PromptMessage]:
    """Склеить все system-сообщения в одно в начале диалога.

    Шаблоны Qwen3.x в vLLM отклоняют system где-либо, кроме первой позиции
    ("System message must be at the beginning"), а многошаговый агент Arkady
    шлёт system посреди диалога. Без изменений, если system нет или он один
    и первый.
    """
    indexes = [i for i, p in enumerate(prompt_messages) if p.role == PromptMessageRole.SYSTEM]
    if not indexes or indexes == [0]:
        return prompt_messages
    merged = "\n\n".join(
        text for text in (system_text(prompt_messages[i]) for i in indexes) if text.strip()
    )
    rest = [p for p in prompt_messages if p.role != PromptMessageRole.SYSTEM]
    return [SystemPromptMessage(content=merged), *rest] if merged else rest


def translate_parameters(model_parameters: dict[str, Any]) -> dict[str, Any]:
    """Параметры UI → тело OpenAI-запроса.

    `enable_thinking` (Qwen3.6/3.8) у vLLM передаётся через
    `chat_template_kwargs`, а не полем верхнего уровня. `reasoning_effort`
    (GPT-OSS) уходит как есть.
    """
    params = dict(model_parameters)
    if "enable_thinking" in params:
        params["chat_template_kwargs"] = {"enable_thinking": bool(params.pop("enable_thinking"))}
    return params


class IntelionOpenAIBackend(OAICompatLargeLanguageModel):
    def invoke_open_model(
        self,
        model: str,
        credentials: Mapping[str, Any],
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, Any],
        tools: list[PromptMessageTool] | None,
        stop: list[str] | None,
        stream: bool,
        user: str | None,
    ) -> LLMResult | Generator:
        return self._invoke(
            model,
            openai_credentials(model, credentials),
            hoist_system_messages(list(prompt_messages)),
            translate_parameters(model_parameters),
            tools,
            list(stop) if stop else None,
            stream,
            user,
        )

    def count_tokens(
        self,
        model: str,
        credentials: Mapping[str, Any],
        prompt_messages: list[PromptMessage],
        tools: list[PromptMessageTool] | None,
    ) -> int:
        return self.get_num_tokens(model, openai_credentials(model, credentials), prompt_messages, tools)

    def validate_open_model(self, model: str, credentials: Mapping[str, Any]) -> None:
        self.validate_credentials(model, openai_credentials(model, credentials))


def custom_open_model_schema(model: str) -> AIModelEntity:
    """Схема для открытой модели, добавленной вручную через «Добавить модель».

    Возможности такой модели неизвестны, поэтому только безопасный минимум:
    tool-call (агентам без него не работать — если модель не умеет, Intelion
    вернёт ошибку явно), контекст и потолок ответа по самой маленькой модели
    каталога. Подписи только en_US: I18nObject в SDK не знает ru_RU, а
    недостающие переводы заполняет английским.
    """
    return AIModelEntity(
        model=model,
        label=I18nObject(en_US=model),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.CUSTOMIZABLE_MODEL,
        features=[ModelFeature.TOOL_CALL, ModelFeature.STREAM_TOOL_CALL],
        model_properties={ModelPropertyKey.MODE: LLMMode.CHAT.value, ModelPropertyKey.CONTEXT_SIZE: 32768},
        parameter_rules=[
            ParameterRule(
                name="temperature",
                use_template="temperature",
                label=I18nObject(en_US="Temperature"),
                type=ParameterType.FLOAT,
            ),
            ParameterRule(
                name="max_tokens",
                use_template="max_tokens",
                label=I18nObject(en_US="Max Tokens"),
                type=ParameterType.INT,
                default=4096,
                min=1,
                max=32768,
            ),
        ],
        pricing=PriceConfig(input=Decimal(0), output=Decimal(0), unit=Decimal("0.000001"), currency="RUB"),
    )
