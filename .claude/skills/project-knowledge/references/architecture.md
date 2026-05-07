# Architecture

## Purpose

Technical architecture overview for the current bot implementation.

---

## Tech Stack

- **Telegram Bot:** Python + aiogram 3.x with FSM
- **STT:** faster-whisper
- **LLM:** Qwen2.5:7b via Ollama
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
3. LLM + deterministic pre-parse extract:
   - product type
   - params
   - object name
   - client name / company name
   - optional phone
   - quantity
   - desired delivery date
   - delivery city
4. If fields are missing, the bot asks for them in one grouped follow-up.
5. Manager answers with one text or voice message.
6. Bot shows one confirmation screen for all products.
7. For balconies, bot additionally shows default height/color confirmation.
8. Before calculation, bot synchronizes the local calculator file from YouGile if a newer one exists there.
9. Excel calculator is filled, drawing is inserted, KPI PDF is exported.
10. Google Sheets is updated.
11. YouGile card is created and receives KPI + drawing attachments.
12. KPI is delivered back to the manager in Telegram.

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
- plain document-name notes in task chat and `description`, for example `КП: <filename>` and `Чертёж: <filename>`

Do not save raw URLs, hidden links, or clickable HTML links anywhere in the YouGile card text. Files are already stored in YouGile as task uploads.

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
- `Ограждения для незадымляемых переходов` -> `Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx`
- `Короба кондиционеров` -> `Калькуляция короба кондиционеров +КП автомат с удлинителем.xlsx`
- `Реечные фасады` -> `КАЛЬКУЛЯТОР фасады с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж v3.xlsx`
- `Реечные потолки` -> `КАЛЬКУЛЯТОР потолки с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж V5 Редактируемый.xlsx`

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
