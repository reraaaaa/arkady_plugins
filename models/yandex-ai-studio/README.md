## Overview

Плагин под **Yandex AI Studio** — текстовые (чат) модели. Тело запроса/ответа — стандартный OpenAI-совместимый `/chat/completions` (та же логика, что у generic `openai-api-compatible`), но два отличия, которые generic-плагин сам не умеет:

1. **Авторизация**: `Authorization: Api-Key <ключ>`, а не `Bearer <ключ>`.
2. **Адресация модели**: `gpt://<folder_id>/<model>`, а не голое имя — `folder_id` подставляется автоматически (`models/llm/llm.py`).

Только LLM (чат-модели). Embeddings/rerank/tts/speech2text и генерация изображений (`art://…`) — вне охвата этого плагина: в CyberAI Vector уже своя эмбеддинг-модель (BGE-M3, dense+sparse), а под остальное отдельного запроса не было.

**Почему именно OpenAI-совместимый эндпоинт, а не «родной» gRPC/REST Foundation Models API Yandex** — у Yandex Cloud два параллельных API-поверхности с разной полнотой фич (см. `github.com/yandex-cloud/cloudapi`, `yandex/cloud/ai/foundation_models/v1/text_generation/text_generation_service.proto`): в специализированном API поле `tools` в `CompletionRequest` присутствует в схеме, но explicitly помечено как **`unsupported, ignored`** — tool-calling там не поддерживается вообще. OpenAI-совместимый `/v1/chat/completions`, которым пользуется этот плагин, tool-calling поддерживает и был проверен живым ключом (см. ниже) — это не совпадение, а причина выбора именно этого эндпоинта.

## Источники

Каталог моделей, контексты, цены и параметры сверены с официальной документацией
**2026-12-07** (капчи больше нет, страницы читаются):
- модели — https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models
- тарификация — https://aistudio.yandex.ru/ru/docs/ai-studio/pricing
- история изменений — https://aistudio.yandex.ru/ru/docs/ai-studio/release-notes/
- рассуждения — https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/chain-of-thought
- вызов функций и структурированный вывод — разделы concepts/generation/function-call и structured-output

Схема авторизации и формат model URI изначально взяты из исходников официального SDK
[`yandex-cloud/yandex-ai-studio-sdk`](https://github.com/yandex-cloud/yandex-ai-studio-sdk) и совпадают с докой.

### Каталог (v0.0.7)

| Модель | Контекст | ₽ за 1000 токенов (вход / выход) | Заметки |
|---|---|---|---|
| `yandexgpt-5.1` (Pro 5.1) | 32 768 | 0,8 / 0,8 | без рассуждений |
| `yandexgpt-5-pro` (Pro 5) | 32 768 | 1,2 / 1,2 | |
| `aliceai-llm` | 65 536 | 0,5 / 1,2 | 128k, временно ограничен Yandex до 65 536 |
| `aliceai-llm-flash` | 65 536 | 0,1 / 0,2 | |
| `glm-5.4` | 262 144 | 0,6 / 1,2 | добавлена Yandex 02.12.2026; tool-call проверен 2026-12-09 |
| `deepseek-v4.1-flash` | 524 288 | 0,3 / 0,5 | 1M, временно ограничен до 524 288; `reasoning_effort`; tool-call проверен 2026-12-09 |
| `qwen3.6-35b-a3b` | 262 144 | 0,2 / 0,3 | единственная с vision |

Цены — синхронный режим, с НДС, без кешированных токенов и токенов инструментов (их в доке
считают отдельно). В yaml это `unit: 0.001` (цена за 1000 токенов).

Убраны в v0.0.7 (отключены или нет в каталоге Yandex на 2026-12-07): `deepseek-v4-flash` и
`yandexgpt-5-lite` (отключены 15.11.2026), `qwen3-235b-a22b-fp8` (не поддерживается с 30.09.2026),
`gpt-oss-120b`, `gpt-oss-20b` (нет в списке моделей). Замена для `deepseek-v4-flash` —
`deepseek-v4.1-flash`.

### Базовые URL — сверить живым ключом

В доке во всех примерах OpenAI-совместимого API — `https://ai.api.cloud.yandex.net/v1`
(и `.../v1/responses` для Responses API). Плагин по-прежнему по умолчанию ходит на
`https://llm.api.cloud.yandex.net/v1` и `https://rest-assistant.api.cloud.yandex.net/v1/responses`,
которые работали при проверке в августе–сентябре. Менять дефолт вслепую не стали: сначала
проверить новый адрес живым ключом, потом переключить. Поле «API Base URL» можно поменять в
форме и сейчас.

## Configure

Введи:
- **API Key** — статический API-ключ Yandex Cloud.
- **Folder ID** — идентификатор каталога Yandex Cloud (без него нельзя собрать `gpt://<folder_id>/<model>`).
- **API Base URL** — предзаполнен (`https://llm.api.cloud.yandex.net/v1`), менять не нужно, если не используется preprod-контур.

Для произвольной модели (`customizable-model`) в поле "Model Name" можно ввести либо короткое имя (`yandexgpt-5.1`), либо сразу готовый URI (`gpt://<folder_id>/yandexgpt-lite/latest@<суффикс>` — например, для дообученной модели).

## Проверено живым ключом (2026-08-17, каталог того времени)

- **Базовый chat completions** — работает (`yandexgpt-lite`, ответ корректный).
- **Tool-calling (function calling), non-stream и stream** — работает надёжно на всех проверенных моделях: и вызов тула (`tool_calls` с валидным JSON в `arguments`), и обработка результата (`role: tool` → связный финальный ответ). Проверено и на простых примерах, и на реальной многоходовой истории с системным промптом ИБ-агента (`search_npa`/`search_bestpractices`) — воспроизвести "модель описывает вызов тула текстом вместо настоящего tool_call" (баг, замеченный в реальном чате Arkady) через прямой API не удалось ни разу за несколько попыток; вероятнее всего разовая случайность семплирования модели, а не системная проблема плагина/SDK.
- **Vision (изображения)** — эмпирически проверено на всех 9 моделях каталога (base64 PNG в `image_url`, живой ключ). Поддерживает только **`qwen3.6-35b-a3b`** (реально анализирует картинку). Остальные 8 — либо честно отвечают "не вижу изображение", либо падают структурной ошибкой (`qwen3-235b-a22b-fp8`: `"is not a multimodal model"`). `features: vision` выставлена только у `qwen3.6-35b-a3b.yaml`.
- **`reasoning_content`** — модели каталога (минимум `qwen3.6-35b-a3b`, `deepseek-v4-flash`, `gpt-oss-120b/20b`) реально возвращают отдельное поле `reasoning_content` в ответе (не `<think>`-обёртку внутри `content`). Base-класс SDK (`OAICompatLargeLanguageModel`) умеет стримить его через `_wrap_thinking_by_reasoning_content` — worked as-is в тестах, отдельного форка под Yandex не потребовалось.

## Проверено живым ключом 2026-12-09 (под генератор политик)

Документация AI Studio не содержит таблицы возможностей по моделям (tools, лимит
вывода), поэтому проверяли напрямую через `/v1/chat/completions`.

- **Tool-calling** у `aliceai-llm`, `glm-5.4`, `deepseek-v4.1-flash` работает: настоящие
  `tool_calls`, non-stream и stream, многоходовая история с промптом методолога ИБ.
  Поведение агентом разное: `aliceai-llm` сделала один поиск и написала короткую главу
  (как агент слабая); `glm-5.4` и `deepseek-v4.1-flash` ищут много, `glm-5.4` часть
  запросов пишет по-английски. В stream без запрета обе последние зовут несколько
  инструментов параллельно.
- **Длинная правка текста** (6 глав ≈ 83 тыс. символов → JSON с теми же ключами,
  `max_tokens` 32000): `aliceai-llm` справилась (вход 15,4K / выход 13,4K токенов,
  ~4,7 мин, `finish_reason: stop`); `glm-5.4` потратила все 32K на рассуждения
  (пустой ответ), `deepseek-v4.1-flash` — 18,5K на рассуждения и обрезанный ответ.
  Для таких задач у рассуждающих моделей нужен `reasoning_effort: low` (не проверялось).
- Токенизатор `aliceai-llm` для русского заметно экономнее: тот же текст ≈ 15K токенов
  против ≈ 20–22K у `glm-5.4` / `deepseek-v4.1-flash`.

## Известные ограничения / не проверено

- **Структурированный вывод и инструменты нельзя передавать в одном запросе** (ограничение Yandex по доке).
- `reasoning_effort` (low / medium / high) выставлен только у `deepseek-v4.1-flash` — в доке он подтверждён для неё; у остальных моделей поддержку видно на карточке модели в консоли AI Studio. В Responses API плагин передаёт его как `reasoning.effort`.

- `top_p` / `frequency_penalty` / `presence_penalty` **намеренно не выставлены** в parameter_rules — официальный SDK (`ChatModelConfig`) не документирует их как поддерживаемые поля тела запроса; отправка неизвестных полей может дать `400` у строгих бэкендов.
- `user_identity_support` по умолчанию `no_support` (топ-уровневый параметр `user` не отправляется) — не подтверждено, принимает ли Yandex этот параметр.
- Каталог сверен с докой 2026-12-07. Yandex регулярно выводит модели из эксплуатации (см. историю изменений) — при обновлении плагина сверять список заново. Новые модели добавлять по тому же шаблону; tool-call и vision подтверждать живым ключом.
