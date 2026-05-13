# Architecture

## Purpose

Technical architecture overview for the current bot implementation.

---

## Tech Stack

- **Telegram Bot:** Python + aiogram 3.x with FSM
- **STT:** faster-whisper
- **LLM:** Ollama model from `OLLAMA_MODEL` (`qwen2.5:7b` by default)
- **Excel automation:** xlwings (COM, Windows only)
- **PDF drawing conversion:** PyMuPDF
- **Local database:** SQLite
- **Google Sheets:** Sheets API v4
- **YouGile:** REST API via `aiohttp`
- **Scheduler:** APScheduler

---

## Runtime constraints

- Windows machine with Excel installed
- STT and LLM must not run simultaneously
- Excel COM is blocking and must run in executor
- Telegram network may be temporarily unavailable on startup, so bot startup must survive transient `TelegramNetworkError` and retry polling

---

## Project structure

```text
bot/
  products/
    registry.py
  handlers/
    intake.py
    digest.py
    admin.py
    reports.py
  services/
    stt.py
    llm.py
    excel.py
    sheets.py
    yougile.py
    contacts.py
    reporting.py
  locks.py
  middleware.py
  scheduler.py
  states.py
  main.py

tests/
data/
docs/
.claude/skills/project-knowledge/references/
```

---

## Core flow

1. Employee sends text, voice, or a drawing.
2. Voice goes through STT.
3. Deterministic extraction runs first and records `ExtractedField(value, source, validated, reason)`.
4. LLM fills missing/unclear values and must not overwrite deterministic values already found:
   - product type
   - params
   - object name
   - client name / company name
   - optional phone
   - quantity
   - desired delivery date
   - delivery city
5. If fields are missing, the bot asks for them in one grouped follow-up.
6. Manager answers with one text or voice message.
7. Bot shows one confirmation screen for all products.
8. If the product config declares defaults-confirmation fields, bot shows a defaults confirmation before external writes.
9. Before calculation, bot saves a SQLite draft and runs Excel preflight:
   - calculator file exists
   - calculator file is not locked
   - Excel COM can start
10. Bot synchronizes the local calculator file from YouGile if a newer one exists there.
11. Excel calculator is filled, drawing is inserted, KPI PDF is exported.
12. Google Sheets is updated.
13. YouGile card is created and receives KPI + drawing attachments.
14. KPI is delivered back to the manager in Telegram.

---

## Product registry

`bot/products/registry.py` is the product-contract source of truth.

Each `ProductConfig` contains:
- stable `product_id`
- canonical `display_name`
- `version`
- current aliases and historical names
- product-required params
- Excel param map and delivery-city cell
- YouGile column
- calculator filename and YouGile calculator-card titles
- defaults
- FSM behavior: quantity param mapping, length normalization, length-based routing, and defaults-confirmation fields
- critical fields for confirmation policy

Legacy names are mapped through `HISTORICAL_PRODUCT_NAMES`; new output should use canonical `display_name`.

---

## Request resilience and observability

Every intake request gets a SQLite `request_id`.

SQLite tables:
- `requests` — request lifecycle
- `request_drafts` — validated params/order metadata saved before Excel
- `operation_log` — append-only external-operation log with `request_id`, `stage`, `status`, `external_id`
- `failures` — user-visible failures for admin recovery

Structured JSON logs are emitted through `bot.structured_logs` for LLM, Excel, Sheets, and YouGile stages.

External writes are idempotent by `request_id`:
- `sheets` checks the request-id column before inserting a product row and returns the existing row when found.
- `yougile_card`, `yougile_pdf`, and `yougile_drawing` are tracked as separate operation stages so retry can reuse the task id or uploaded-file result without repeating earlier writes.
- `excel` can be reused only when the exported PDF still exists locally; otherwise the calculator step runs again.

---

## Mandatory request fields

A request must not go to calculation without:

- object name
- client name / company name
- delivery date
- delivery city
- quantity
- product-required params

`client_phone` is optional.

---

## Google Sheets model

Sheet: `План МОП по СО (копия)`

Hierarchy:
- bold object row
- contractor row under object
- product row under contractor

Important columns:
- `A` — hierarchy text
- `B` — delivery city
- `C` — amount
- `E:P` — task/date columns:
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

Column `D` stores the internal `request_id` for idempotent bot retries.

Colors:
- gray — planned
- red — priority
- yellow — in progress
- green — done
- white — KPI created by the bot, not an active digest task unless manually colored as a task status

---

## Digest model

Digest is built from Sheets hierarchy and task columns `E:P`. A digest item is a specific task cell, not only a product row.

Rendered item format:

- `Объект — Контрагент — Продукт — Задача (дата), Статус`

Delivery:
- scheduled morning digest at 09:00: overdue tasks and tasks for today
- manual admin command `/digest`: same as morning digest
- scheduled evening digest at 18:00: tasks marked done today
- admin command `/stats [days]`: SQLite business summary for recent requests and KP output
- admin command `/dryrun <request text>`: runs intake extraction/FSM validation without Excel, Sheets, or YouGile writes
- command `/resume [request_id]`: restores an unfinished SQLite draft into FSM state and continues remaining external steps via `operation_log`

Actions:
- `Выполнено`
- `Перенести`

No-plan assignment is not handled in Telegram digest. Managers assign missing task dates manually in Google Sheets to keep digest output short.

---

## YouGile model

### Product cards

Title format:
- `{object_name} — {product_type}`

No separate manager task is created.

### Attachments

The card receives:
- KPI PDF uploaded to the task
- drawing uploaded to the task, if present
- document notes in task chat and `description`, rendered as clickable filenames, for example `КП: <a href="uploaded_url"><filename></a>` and `Чертёж: <a href="uploaded_url"><filename></a>`

Do not show raw `yougile.com/user-data/...` URLs as visible text. The visible text must be the readable filename, with the uploaded URL only inside the anchor target.

### Calculator synchronization

Column:
- `КАЛЬКУЛЯТОРЫ` -> `04bf7880-997f-4c42-819e-92c9bb7824ab`

Matching rule:
- local filename and the uploaded YouGile Excel filename must match
- calculator task lookup uses the product's known card-title aliases
- freshness check:
  - prefer file date
  - fallback to task update date

Known calculator cards:
- `Ограждения для застеклённых лоджий` -> `Калькуляция_балконные_ограждения_для застекленных лоджий` or `Балконные ограждения (застекленные лоджии)`
- `Ограждения для незадымляемых переходов` -> `Ограждения незадымляемых переходов КП + Спецка`
- `Короба кондиционеров` -> `Короба кондиционеров + КП автомат`
- `Реечные фасады` -> `Реечный фасад и профнастил +КП (для клиентов и менеджеров)`
- `Реечные потолки` -> `Реечный потолок Т-профиль +КП (для клиентов и менеджеров)`

Local calculator filenames:
- `Ограждения для застеклённых лоджий` -> `Калькуляция_балконные_ограждения_для застекленных лоджий+ЧМ+_КП_новое 2026.xlsx`
  - variant `до_4000` -> `Калькуляция_балконные_ограждения_для застекленных лоджий+ЧМ+_КП_новое 2026.xlsx`
  - variant `более_4000` -> `Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx`
- `Ограждения для незадымляемых переходов` -> `Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx`
- `Короба кондиционеров` -> `Калькуляция короба кондиционеров +КП автомат С УДЛИНИТЕЛЕМ V2.xlsx`
  - variant `с_удлинителем` -> `Калькуляция короба кондиционеров +КП автомат С УДЛИНИТЕЛЕМ V2.xlsx`
  - variant `без_удлинителя` -> `Калькуляция короба кондиционеров +КП автомат БЕЗ УДЛИНИТЕЛЯ V2.xlsx`
- `Реечные фасады` -> `КАЛЬКУЛЯТОР фасады с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж v3.xlsx`
- `Реечные потолки` -> `КАЛЬКУЛЯТОР потолки с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж V6 Редактируемый.xlsx`

---

## Excel rules

### Common KPI rules

- In KPI title line:
  - `Коммерческое предложение. Объект "<OBJECT_NAME>"`
- After storage clause:
  - item `11` with desired delivery date

### Drawing insertion

- named range: `МЕСТО_ЧЕРТЕЖА`
- image files inserted directly
- PDF drawings converted via PyMuPDF first

### Delivery city cells

- `Ограждения для застеклённых лоджий` -> `Балконы!B1`
- `Ограждения для незадымляемых переходов` -> `Балконы!D1`
- `Реечные потолки` -> `Потолки!C2`
- `Реечные фасады` -> `Фасады!C2`
- `Короба кондиционеров` -> `Короба!B1`

---

### Product parameter cells

- `Ограждения для застеклённых лоджий`:
  - `длина` -> `Балконы!C4`
  - `высота_общая` -> `Балконы!C5`
  - `цвет` -> `Балконы!C10`
  - `количество` -> `Балконы!C15`
- `Ограждения для незадымляемых переходов`:
  - `длина` -> `Балконы!C4`
  - `высота_общая` -> `Балконы!C5`
  - `цвет` -> `Балконы!C13`
  - `количество` -> `Балконы!C17`

For both products, only `длина` is product-required at intake. Height, color, and quantity are filled from defaults/common quantity when the manager does not provide them.

---

## Balcony-specific rule

- If balcony length is `4000 mm` or less, keep `Ограждения для застеклённых лоджий`.
- If balcony length is greater than `4000 mm`, switch to `Ограждения для незадымляемых переходов`, use the smoke-passage calculator path, and warn the manager about the product replacement.
