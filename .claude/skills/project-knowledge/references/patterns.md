# Patterns & Conventions

Coding conventions, development workflow, and project-specific practices.
For universal coding standards, see `~/.claude/skills/code-writing/references/universal-patterns.md`.

---

## Project-Specific Code Patterns

### aiogram FSM
All multi-step flows (order intake, date selection, digest rescheduling) use aiogram FSM states. State classes live in `bot/states.py`. Handlers register against specific states to avoid message collisions between concurrent users.

### Sequential STT → LLM execution
faster-whisper and Ollama must NOT run simultaneously — 8 GB RAM constraint. Use an asyncio lock or a task queue to serialize heavy inference calls across users.

### Excel COM is blocking
xlwings COM calls are synchronous and blocking. Run them in `asyncio.get_event_loop().run_in_executor(None, ...)` to avoid blocking the bot event loop.

### Named range `МЕСТО_ЧЕРТЕЖА`
Each Excel calculator has a named range `МЕСТО_ЧЕРТЕЖА` on the КП sheet. The drawing insertion code always finds the range by name, never by hard-coded cell address.

### Google Sheets color encoding
Cell background colors carry business meaning — never set them arbitrarily:
- **White + date** = action completed (written by bot automatically after КП send)
- **Gray + date** = next step planned (written after employee picks a date)
- **Green** = manager confirmed done via digest button (written on callback)

### YouGile column routing
Product type → column UUID mapping is static config (loaded from env or a config dict), not discovered at runtime. See `old/project-brief.md` for all UUIDs.

---

## Git Workflow

### Branch Structure

- **`main`** — Stable, tested code. Merge from `dev` only after manual verification.
- **`dev`** — Active development. All feature work happens here.

### Testing Requirements

- **On commit:** Run unit tests for changed modules.
- **On merge to main:** Full test suite must pass.

### Security & Quality Gates

- **Pre-commit:** Do not commit `.env`, `*.key`, `credentials.json`, `data/contacts.db`, `calculators/*.xlsx`. All covered by `.gitignore`.
- Excel calculator files are large binaries — keep them in `calculators/` (gitignored) and document the filenames in architecture.md.

---

## Testing & Verification

### Test Infrastructure

- **Framework:** pytest + pytest-asyncio
- **Run:** `pytest tests/`
- **No test DB:** contacts.db replaced with in-memory SQLite in tests (`sqlite:///:memory:`)
- **No real Excel in tests:** xlwings calls mocked; test only the parameter-mapping logic
- **No real Sheets/YouGile in tests:** HTTP calls mocked with `aioresponses`

### Agent Verification Methods

**Telegram Bot**
- **Method:** Send test messages directly to the bot in Telegram
- **Setup:** Bot must be running locally; use a personal Telegram account

**Google Sheets**
- **Method:** Read the target sheet via the API after bot action and assert cell values/colors
- **Setup:** Service account credentials in `.env`

### User Verification Methods

**КП PDF content**
- **What to check:** Open the generated PDF, verify all filled parameters match input
- **Why agent can't:** No PDF content reading capability without extra tooling

**Excel formula recalculation**
- **What to check:** Open the calculator in Excel and confirm totals updated correctly
- **Why agent can't:** COM automation is fire-and-forget; formula output only visible in Excel

---

## Business Rules

### Google Sheets CRM flow after КП

1. Bot writes today's date in "КП" column → white cell (= completed)
2. Bot asks: "When to plan Счет и Договор?"
3. Options: `+3 days` / `+7 days` / `+14 days` / `Custom date`
4. Bot writes chosen date in "Счет+Договор" column → gray cell (= planned)

### Morning digest logic

**Section order:** Overdue (date < today, not green) → Today (date = today) → No plan (no gray cell in any step column).

**Digest button actions:**
- `✅ Выполнено` → cell turns green
- `📅 Перенести` → bot asks new date → gray cell updated with new date
- `📅 Назначить` (no-plan items) → bot asks step type + date → gray cell created

### Product → YouGile column mapping

| Product | Column UUID |
|---------|-------------|
| Реечные фасады | `a4e0fe0c-a6cc-43f0-b0dd-1758e9c60d26` |
| Реечные потолки | `8dff1230-29d0-4c15-84af-5ae2059419e8` |
| Балконы / ограждения | `86808840-3106-4634-a46b-97d3ca168940` |
| Короба кондиционеров | `9cb0136b-aba1-4d4a-910c-4e9ab8ef0578` |
| Незадымляемые переходы | `e9190aa0-096d-4a07-8280-fc918168209c` |
| Ограждение СВАРКА | `3200a208-dff6-49d1-810e-be3081848f89` |
| КАЛЬКУЛЯТОРЫ | `04bf7880-997f-4c42-819e-92c9bb7824ab` |

**Manager board:** Задачи Менеджер — `ec7be52f-4133-4e3a-9af0-ba8007afce85`
