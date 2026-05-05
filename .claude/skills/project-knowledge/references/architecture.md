# Architecture

## Purpose
Technical architecture overview for AI agents. Helps agents understand HOW the system is built.

---

## Tech Stack

**Telegram Bot:** Python + aiogram 3.x with FSM
- **Why:** Async framework with built-in FSM for multi-step conversation flows (order intake, date selection, digest interactions)

**STT:** faster-whisper (model: `small`)
- **Why:** Local inference, no cloud dependency, adequate quality for Russian speech

**LLM:** Qwen2.5:7b Q4_K_M via Ollama
- **Why:** Runs on 8 GB RAM, structured JSON output, good Russian language support; no cloud API needed

**Excel automation:** xlwings (COM)
- **Why:** Calculators use complex built-in Excel formulas that must recalculate inside Excel; COM automation opens the actual Excel process, fills cells, lets formulas run, then exports PDF via PrintToPDF

**Local database:** SQLite
- **Why:** Simple contacts book (client name/phone/telegram); no concurrency requirements

**Google Sheets:** google-api-python-client (Sheets API v4)
- **Why:** CRM already exists there; API provides cell read/write and background color control needed for color-coded planning logic

**YouGile:** REST API (aiohttp)
- **Why:** Task tracking system already in use; API creates product cards per order

**Constraints:** Windows server, 8 GB RAM. STT and LLM run sequentially (not simultaneously) to stay within memory budget.

---

## Project Structure

```
/
├── bot/
│   ├── handlers/          # aiogram message/callback handlers
│   │   ├── order.py       # order intake FSM
│   │   ├── digest.py      # morning digest callbacks
│   │   └── contacts.py    # contact book commands
│   ├── states.py          # FSM state definitions
│   ├── keyboards.py       # inline keyboard builders
│   └── main.py            # bot startup, dispatcher setup
├── services/
│   ├── stt.py             # faster-whisper transcription
│   ├── llm.py             # Ollama client, JSON extraction prompt
│   ├── excel.py           # xlwings: fill calculator, insert drawing, export PDF
│   ├── sheets.py          # Google Sheets: read plan, write cells, set colors
│   ├── yougile.py         # YouGile REST: create product cards
│   ├── contacts.py        # SQLite contacts CRUD
│   └── digest.py          # digest builder: read sheets, format message
├── calculators/           # Excel .xlsx files (not committed to git — large binaries)
│   ├── balcony.xlsx
│   ├── transitions.xlsx
│   ├── ceilings.xlsx
│   ├── facades.xlsx
│   └── ac_covers.xlsx
├── data/
│   ├── contacts.db        # SQLite database (not committed)
│   └── tmp/               # temp PDFs and drawings
├── tests/
├── .env                   # secrets (not committed)
├── .env.example
└── requirements.txt
```

---

## Key Dependencies

**Critical packages:**
- `aiogram` — Telegram bot framework with FSM and inline keyboards
- `faster-whisper` — local STT for voice messages
- `ollama` — Python client for local Qwen2.5:7b LLM
- `xlwings` — Excel COM automation (Windows only, Excel must be installed)
- `google-api-python-client` + `google-auth` — Google Sheets API v4
- `aiohttp` — async HTTP for YouGile REST API calls
- `apscheduler` — morning digest scheduler (daily cron)

---

## External Integrations

**Telegram Bot API**
- **Purpose:** Primary interface — receive messages, send responses, inline keyboards for digest
- **Auth method:** `BOT_TOKEN` env var; aiogram manages long-polling

**Google Sheets API**
- **Purpose:** CRM read/write — "План МОП по СО (копия)" tab; color-coded cell tracking
- **Auth method:** Service account `archprodiz-sheets@archprodiz-bot.iam.gserviceaccount.com`; JSON file path in `GOOGLE_SERVICE_ACCOUNT_JSON` env var
- **Spreadsheet ID:** `1u1GA8FlM5xCf6Rrr35lDS4fqPkr5-27z7J1xgJSkMqE` (must be native Google Sheets format, not .xlsx — API returns 400 "Office file" for uploaded xlsx)
- **Tab sheetId:** `355444694` for "План МОП по СО (копия)" — resolved dynamically by name via `_get_sheet_id()` in sheets.py

**YouGile REST API**
- **Purpose:** Create product cards in "База заданий" board by product type
- **Auth method:** `YOUGILE_API_KEY` env var; Bearer token header
- **Base URL:** `https://ru.yougile.com/api-v2/`
- **Known IDs:** see `old/project-brief.md` for board/column UUIDs

**Ollama (local)**
- **Purpose:** LLM inference — extract product type, parameters, client contact from free text
- **Auth method:** No auth; `OLLAMA_BASE_URL` defaults to `http://localhost:11434`

**Excel COM (local)**
- **Purpose:** Fill calculator cells, trigger formula recalculation, export КП sheet as PDF
- **Auth method:** N/A — local Windows COM automation via xlwings; Excel must be installed
- **Headless mode:** Must open with `xw.App(visible=False, add_book=False)` + `display_alerts=False` + `update_links=False`; otherwise Excel opens visibly with "Update links" dialog blocking automation

---

## Data Flow

Employee sends voice/text/image to bot → if voice: faster-whisper transcribes → LLM (Qwen2.5:7b) extracts product type + parameters + **object_name** (construction site/ЖК name) + **client_name/company_name** + optional **client_phone** + **quantity** (units) + **delivery_date** as JSON; if any required field is missing, bot asks follow-up questions one by one. A request must not proceed to calculation without **object_name**, **client_name/company_name**, **quantity**, **delivery_date**, and product-required params; **client_phone** is optional and collected when the manager wants to send the finished KP directly to the client. For balcony railings, the bot also shows default assumptions (height `1250 mm`, color `RAL 9005`) and lets the manager keep or change them before calculation → (1) xlwings opens matching Excel calculator, fills cells, optionally inserts drawing at `МЕСТО_ЧЕРТЕЖА` named range, exports КП sheet as PDF; in every KP the title line `Коммерческое предложение` must be extended with `Объект "{object_name}"`, and after the storage clause the bot must add item `11`: `Желаемая дата поставки на объект: {delivery_date}`; (2) Google Sheets API writes hierarchically in "План МОП по СО (копия)": finds/creates bold **Object row** (object_name) → finds/creates **Contractor row** (contact_name) under it → inserts **Product row** with today's date in column **D** "КП" (white cell); (3) YouGile API creates product card titled `{object_name} — {product_type}` in the matching column → bot confirms "✅ Заявка принята".

Morning digest (daily at configured time): Sheets API reads "План МОП по СО (копия)" → digest builder categorizes rows into overdue / today / no plan → bot sends formatted message with inline buttons → callback handlers update cell colors (green = done, gray = rescheduled).

---

## Data Model

**Database:** SQLite (local file `data/contacts.db`)

### Main Tables

**contacts**
- Purpose: Client contact book — store and look up clients by Telegram or phone
- Key fields: `id`, `telegram_id` (nullable), `name`, `phone` (nullable), `created_at`
- Relationships: Referenced by order history (future)

### Key Constraints

- **Unique constraints:** `contacts.telegram_id` unique when not null; `contacts.phone` unique when not null
- **Required fields:** `contacts.name` is NOT NULL

### Migration Strategy

**Tool:** Manual SQL scripts (schema is minimal, no migration framework needed at this stage)

**Process:** Schema created on first run via `CREATE TABLE IF NOT EXISTS`.

### Sensitive Data

**PII fields:**
- `contacts.name` — client full name
- `contacts.phone` — client phone number
- `contacts.telegram_id` — Telegram user ID

All stored locally on the Windows server, not transmitted to cloud services.
