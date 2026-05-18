# Движение заявки

Актуальный рабочий поток Telegram-бота после последних доработок.

## Основные правила

- Заявка не уходит в расчёт без:
  - наименования объекта
  - имени клиента / названия компании
  - желаемой даты поставки
  - города поставки
  - количества
  - обязательных параметров продукта
- Телефон клиента опционален.
- Если не хватает нескольких полей, бот спрашивает их одним сообщением.
- Менеджер может ответить одним текстом или голосом.
- Для балконов бот показывает дефолты перед расчётом:
  - высота `1250 мм`
  - цвет `RAL 9005`
- Если длина балконного ограждения `4000 мм` или меньше, продукт остаётся `Ограждения для застеклённых лоджий`.
- Если длина балконного ограждения больше `4000 мм`, бот должен предупредить менеджера, заменить продукт на `Ограждения для незадымляемых переходов` и использовать соответствующий калькулятор.

## Intake flow

```mermaid
flowchart TD
    A([Сотрудник]) -->|голос| B[STT: faster-whisper]
    A -->|текст| C[LLM + pre-parse]
    A -->|фото/PNG/JPG/PDF чертежа| D[Сохранить чертёж]
    B --> C
    D --> C

    C --> E{Продукт распознан?}
    E -->|нет| F([Сообщение: нестандартный запрос])
    E -->|да| G{Хватает обязательных полей?}

    G -->|нет| H[Бот спрашивает недостающие поля одним сообщением]
    H -->|ответ текстом или голосом| C

    G -->|да| I[Экран подтверждения для всех продуктов]
    I -->|Отправить| J{Балконы?}
    I -->|Изменить заявку| K[Сбросить state и попросить прислать заново]
    I -->|Отменить| L[Подтверждение отмены]

    J -->|да| M[Показать дефолты: высота 1250, цвет 9005]
    J -->|нет| N[Запустить расчёт]
    M -->|Оставить/изменить| N

    N --> O[Перед расчётом синхронизировать калькулятор из YouGile]
    O --> P[Excel COM: заполнить калькулятор]
    P --> Q[Если есть PDF-чертёж: первая страница в PNG через PyMuPDF]
    Q --> R[Вставить чертёж в МЕСТО_ЧЕРТЕЖА, если диапазон есть]
    R --> S[Экспортировать КП в PDF]

    S --> T[Google Sheets: Объект -> Контрагент -> Продукт]
    T --> U[YouGile: создать карточку]
    U --> V[Прикрепить КП в YouGile]
    V --> W[Прикрепить чертёж в YouGile, если он есть]
    W --> X([Отправить КП пользователю в Telegram])
```

## Что записывается в системы

### Google Sheets

- Иерархия:
  - строка объекта
  - строка контрагента
  - строка продукта
- Колонки:
  - `A` — иерархия объекта / контрагента / продукта
  - `B` — город поставки
  - `C` — сумма
  - `E:P` — задачи плана:
    - `КП`
    - `Счет+Договор`
    - `Запрос на сроки производства`
    - `Запрос логистам на стоимость доставки`
    - `Спецификация`
    - `Оплата`
    - `Чертеж от Александра`
    - `Заказ на производство`
    - `Заказ на закуп`
    - `Контроль сроков производства`
    - `Запрос логистам на доставку`
    - `Отгрузка УПД`

### КП

- В строке `Коммерческое предложение` дописывается:
  - `Объект "<OBJECT_NAME>"`
- После блока хранения добавляется пункт `11`:
  - `Желаемая дата поставки на объект: <DD.MM.YYYY>`
- Город поставки должен заходить в сам калькулятор, чтобы попасть в КП через Excel-логику.

### YouGile

- Создаётся карточка продукта.
- Заголовок карточки:
  - `{object_name} — {product_type}`
- КП PDF и чертёж, если он есть, загружаются через YouGile `upload-file`.
- Во вкладку `Описание` и в чат карточки дописываются кликабельные названия документов:
  - `КП: <a href="uploaded_url"><filename></a>`
  - `Чертёж: <a href="uploaded_url"><filename></a>`
- Raw URL вида `КП: https://yougile.com/user-data/...` не публикуется видимым текстом карточки: менеджер видит только читаемое имя файла.
- `Ограждения для незадымляемых переходов` размещаются в той же YouGile-колонке, что и балконные ограждения.
- В Google Sheets при этом сохраняется фактическое название продукта: `Ограждения для незадымляемых переходов`.

## Digest flow

```mermaid
flowchart TD
    A([09:00 / команда /digest]) --> B[Прочитать Google Sheets]
    B --> C[Собрать задачи из колонок E:P]
    C --> D{Категоризация активных задач}
    D -->|дата < сегодня и не зелёная| E[Просрочено]
    D -->|дата = сегодня и не зелёная| F[Сегодня]

    E --> H[Сообщение в DIGEST_CHAT_ID]
    F --> H

    H -->|Выполнено| I[Ячейка задачи -> зелёная]
    H -->|Перенести| J[Бот спрашивает новую дату и ставит серый статус]

    K([18:00]) --> L[Прочитать Google Sheets]
    L --> M[Найти зелёные задачи с сегодняшней датой]
    M --> N[Сообщение: сделано сегодня]
```

Формат дайджеста:

- `Объект — Контрагент — Продукт — Задача (дата), Статус`
- больше не использовать формат `строка N`
- `Назначить` в Telegram больше не используется; недостающие даты задач назначаются вручную в Google Sheets.

## Runtime note

- На целевой машине команда `python --version` должна отрабатывать напрямую; Windows App Execution Alias для Python отключён, короткая команда `python` снова указывает на рабочий Python.
- Если на старте временно недоступен Telegram API, бот не должен завершаться.
- Ошибки `set_my_commands()` и стартового polling должны переживаться retry-логикой.
## Current resilience additions

- Product contracts now live in `bot/products/registry.py` as `ProductConfig`.
- Intake FSM behavior that differs by product also lives in `ProductConfig`: quantity param passthrough, length normalization, length-based routing, and defaults confirmation.
- Intake creates `request_id` at the start and carries it through FSM, structured logs, drafts, Sheets, and operation log.
- Before external writes, validated params and order metadata are saved in SQLite `request_drafts`.
- Excel preflight checks product calculator file existence, file lock, and Excel COM availability before contacts/Excel work starts.
- External writes append to SQLite `operation_log`: `excel`, `sheets`, `yougile_card`, `yougile_pdf`, `yougile_drawing`.
- Retry/resume reuses completed operations from `operation_log`.
- Before marking a request `completed`, runtime artifact acceptance checks the
  local offer PDF, required operation-log stages, Sheets row, YouGile task/PDF
  result, and drawing stage when a drawing exists. Missing required evidence
  returns `artifact_acceptance` with retry instead of telling the manager the КП
  is ready.
- Offer PDF acceptance requires PyMuPDF render QA; missing renderer is an
  `artifact_acceptance` blocker because `PyMuPDF` is a declared runtime
  dependency. Drawing-backed requests carry drawing
  selection, Excel placement sidecar evidence, final-PDF visual smoke-checks,
  anchor/aspect-ratio checks, and forbidden-zone overlap checks when the
  required tooling/evidence is available.
- Long processing messages include a cancel action. If the manager cancels
  while an external step is running, the current call may finish, but intake
  checks request status before starting the next external step or marking the
  request complete.
- Google Sheets writes internal `request_id` to column `D` and looks it up before inserting a new product row.
- `/resume [request_id]` restores an unfinished draft and continues remaining steps.
- `/resume` and automatic resume prompts restore only drafts with
  `status='draft'`; cancelled drafts are not offered as unfinished requests.
- `/cancelall` clears the current FSM state, marks all active requests for the
  manager as `cancelled_manual`, and marks related non-completed drafts as
  `cancelled`.
- `/dryrun <request text>` runs extraction/FSM validation without contacts, Excel, Sheets, or YouGile side effects.
- `/stats [days]` gives admin a SQLite-backed business summary.
- `OLLAMA_MODEL` controls the local Ollama model; use `python scripts/local_model_quality.py <model>` to compare extraction quality.
- Delivery-city extraction accepts delivery-context wording such as `Доставка
  Хабаровск`, `Поставка на объект во Владивосток`, and `Отгрузка до Артема`
  deterministically, while avoiding false positives from object names such as
  `ЖК Владивосток`.
- Ordinary manager/admin-facing success reports stay business-focused: КП,
  Google Sheets, and YouGile only. Internal `request_id`, UUIDs, selected
  skills, orchestrator/acceptance wording, and debug identifiers stay in
  internal logs/QA payloads.
- Product illustration images may be sent as the first clarification aid, but
  repeated follow-up clarifications must not resend the same image unless this
  is explicitly requested.
- `scripts/orchestrator_gate.py` is the executable orchestrator layer in the
  QA path. It runs product readiness for every registered product and targeted
  regressions for delivery-city recognition, cancelled draft resume prompts,
  retry after restart, manager-facing success captions, and AC-box product
  illustrations before the full pre-deploy test suite.
- `scripts/auto_orchestrator.py` is the lightweight auto-run wrapper for local
  hooks or phase-close checks. It inspects changed files and runs
  `scripts/orchestrator_gate.py` only when orchestrator, product, extraction, or
  product QA surfaces changed; unrelated docs/notes are skipped unless
  `--force` is passed.
- Live and near-live failures are recorded in
  `docs/orchestrator-failure-registry.md`. New failures must be added there
  with their prevention mechanism before they are considered closed.
- Live Telegram verification must not be offered or run until
  `python scripts/orchestrator_gate.py` is green. Use
  `python scripts/pre_deploy_qa.py` for deploy/phase readiness.
- AC-box default rule: omitted `тип_короба` means `С удлинителем`; the bot tells
  the manager that this default was applied and asks for facade thickness if it
  is still missing.

## Real flow verification

- 2026-05-08: real Telegram bot flow was verified by the user for:
  - `Ограждения для застеклённых лоджий`
  - `Ограждения для незадымляемых переходов`
- Verified scope: manager request intake, product routing, Excel calculator execution, КП generation, Google Sheets write, and YouGile card/file writes.
- This confirms the external full-flow for balcony railings and `Ограждения для незадымляемых переходов`. Retry duplicate-prevention is covered by automated regression tests for partial external success: completed contact, Excel, Sheets, and YouGile card stages are reused, and only the failed PDF upload is retried.
- 2026-05-12: real Telegram bot flow was verified by the user for `Короба кондиционеров`.
- The 2026-05-12 verification covered the callback path after pressing `Отправить`, the drawing yes/no decision, and the long external write path. The fix was to answer Telegram callbacks before long-running work, preventing `query is too old` failures.
- 2026-05-12 follow-up: free-form/multiline deterministic parser coverage was added for compact AC-box dimensions and single-length balcony / `Ограждения для незадымляемых переходов` requests. When required product params are found, intake now confirms or asks missing fields before trying the local LLM fallback.
- 2026-05-12 LLM guardrail: Ollama fallback timeout is configurable via `OLLAMA_TIMEOUT_SECONDS` and defaults to 300 seconds. If the local model times out or returns an HTTP/JSON error, intake uses deterministic extraction results and continues to confirmation or missing-field questions when possible.
- 2026-05-13 local check: Ollama is running with `qwen2.5:7b`; a short JSON prompt returned HTTP 200 in about 25 seconds. Full live quality prompts can still exceed 300 seconds on CPU, so covered intake formats must stay deterministic-first. The real multiline AC-box dry-run is covered by `tests/test_intake_logic.py::test_dry_run_freeform_multiline_ac_box_reaches_confirmation_without_ollama`.
- 2026-05-13: user verified the real Telegram full flow for the multiline `Короба кондиционеров` request with compact dimensions (`1000х700х600`). The freshly restarted bot parsed it on the deterministic path and completed request `55`: Excel, Google Sheets row `96`, and YouGile card `2092dac4-8ea6-490c-a9df-78846ef3e2b4` succeeded. Later live inspection showed that direct visible `yougile.com/user-data/...` URLs are flagged by Chrome/Safe Browsing, so card text must show clickable filenames rather than raw URLs.
- 2026-05-13 manager-level drawing follow-up: request `56` proved that AC-box calculators do not have the Excel named range `МЕСТО_ЧЕРТЕЖА`, but do have a visible placeholder text `место для чертежа` in the КП sheet. Drawing insertion now falls back to that placeholder/merged area, preserves image proportions, centers the drawing with padding, and keeps blank AC-box item rows from repeating the product name. If neither range nor placeholder exists, only then Excel skips in-workbook insertion and still uploads the drawing to YouGile.
- 2026-05-13 live manager-level drawing test passed for a fresh AC-box request `57`. Confirmed scope: confirmation prompt, drawing upload, Excel КП generation with drawing placeholder fallback, Google Sheets row `102`, YouGile card `92988156-d036-4118-a656-d7ed714b6eb9`, КП upload, drawing upload, and drawing-selection note.
- 2026-05-13 manager-level clarification follow-up: object detection is common for all products and accepts `жк`, `жилой комплекс`, and `дом` without case sensitivity. Known delivery cities can be accepted as standalone clarification lines, including `Артем` -> `Артём`. LLM waiting text is shown in minutes (`до 5 мин`), not seconds.
- 2026-05-13 manager-level forwarded-message follow-up: consecutive manager text messages are buffered briefly and parsed as one request, so forwarded client fragments like `Кол во корзины 240шт на один дом` plus `570*630*900` are not treated as separate orders. If the product is ambiguous or unknown, intake asks the manager to choose the product with buttons or answer by text/voice, then re-parses the same collected text with the selected product context and asks only the remaining missing fields.
- 2026-05-13 AC-box manager UX follow-up: facade thickness is now asked as `толщина фасада (утеплитель + вент зазор)`. Cassette thickness is a real editable field, defaulting to metal `0,8 мм` and written to the AC-box calculator cassette cells. Compact unlabeled dimensions like `570*630*900` are no longer silently accepted as width/height/depth; the manager must confirm the order or send labeled sizes.
- 2026-05-13 balcony / `Ограждения для незадымляемых переходов` manager edit follow-up: confirmation/edit menus include default fields such as `Высота общая` and `Цвет`, so the manager can change height after parsing. Manager-facing summaries render Russian values (`Тип короба: с удлинителем`, `Цвет: RAL 9005`, `Высота общая: 1250 мм`) and must not leak internal enum values such as `with_extension`.
- 2026-05-13 balcony / `Ограждения для незадымляемых переходов` drawing follow-up: if a КП workbook has no named drawing range and no visible `место для чертежа` placeholder, Excel insertion uses the right-side fallback area of the КП sheet for these products. The drawing is still uploaded to YouGile separately as before.
- 2026-05-13 live QA follow-up: every product path asks `Есть чертёж для этой заявки?` before external writes, including after keeping defaults or changing default height/color. YouGile document notes use clickable filenames, not visible raw URLs.
- 2026-05-15 manager-level reset/report UX follow-up: `/cancelall` no longer
  allows cancelled drafts to reappear as unfinished requests after pressing
  `Готово`. Success captions no longer expose `request_id`, YouGile UUIDs, or
  orchestrator/acceptance evidence; those details remain internal. AC-box
  illustration images are limited to the initial missing-fields prompt and are
  not repeated on every clarification.
- 2026-05-18 AC-box live input approved by user after hotfixes: the initial
  missing-fields prompt shows the direct `Без удлинителя` button when
  `тип_короба` was defaulted to `С удлинителем`, and an ordered reply like
  `570, 650, 900` is accepted as ширина / высота / глубина for `Размеры
  короба`.
- 2026-05-18 balcony live follow-up approved after `8c548c5`: company-like
  answers such as `ООО Маринад` are no longer accepted as `delivery_city`.
  The bot keeps asking for `Город поставки` instead of writing the client name
  into the КП city line.
- 2026-05-19 flexible borders live smoke passed after `55e90f6`: the user
  verified real Telegram requests for both L and T border paths. L request
  `93` completed with `тип_бордюра=l_bordure`, Excel, Google Sheets row `144`,
  YouGile card `60702dd4-4c32-401f-9429-0cc80caa7dc3`, and КП delivery.
  T request `94` completed with `тип_бордюра=t_bordure`, Excel, Google Sheets
  row `147`, YouGile card `ea748ef2-324b-4aa0-95e6-274650aa6864`, and КП
  delivery.
