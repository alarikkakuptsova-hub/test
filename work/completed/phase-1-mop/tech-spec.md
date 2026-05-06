---
created: 2026-04-27
status: approved
branch: dev
size: L
---

# Tech Spec: Фаза 1 — Автоматизация потока МОП

## Solution

Telegram-бот на aiogram 3.x + APScheduler. Принимает голосовые/текстовые заявки, выполняет STT (faster-whisper) и извлечение параметров (Ollama/Qwen2.5), заполняет Excel-калькулятор через COM-автоматизацию (xlwings), экспортирует PDF, обновляет Google Sheets и YouGile, ведёт SQLite-журнал для отчётности. Весь инференс и COM — под asyncio-блокировками (8 GB RAM, один Excel-процесс).

## Architecture

### What we're building/modifying

- **`bot/config.py`** — загрузка .env через pydantic-settings
- **`bot/db.py`** — SQLite: инициализация таблиц, CRUD
- **`bot/locks.py`** — два asyncio.Lock: STT/LLM и Excel COM
- **`bot/states.py`** — FSM-состояния aiogram
- **`bot/middleware.py`** — Whitelist + FSM TTL (30 мин)
- **`bot/scheduler.py`** — APScheduler, 4 cron-задачи
- **`bot/services/stt.py`** — faster-whisper, run_in_executor
- **`bot/services/llm.py`** — Ollama HTTP API, извлечение JSON параметров
- **`bot/services/excel.py`** — xlwings COM, timeout 90s, taskkill при зависании
- **`bot/services/sheets.py`** — Google Sheets API v4, прямое цветовое кодирование
- **`bot/services/yougile.py`** — YouGile REST API, aiohttp
- **`bot/services/contacts.py`** — SQLite contacts (поиск + создание клиента)
- **`bot/services/reporting.py`** — генерация текстового отчёта из таблицы requests
- **`bot/handlers/intake.py`** — основной поток заявки (голос/текст/чертёж)
- **`bot/handlers/digest.py`** — утренний дайджест + inline-callbacks
- **`bot/handlers/admin.py`** — /adduser /removeuser /listusers /recover
- **`bot/handlers/reports.py`** — /report DD.MM.YYYY DD.MM.YYYY
- **`bot/main.py`** — точка входа: bot, dispatcher, middleware, router, scheduler
- **`tests/test_llm_mapping.py`** — маппинг параметров LLM → Excel-ячейки
- **`tests/test_date_parsing.py`** — парсинг дат (+3d/+7d/+14d/своя)
- **`tests/test_sheets_colors.py`** — RGB-значения цветовых статусов

### How it works

```
[Telegram] → aiogram Dispatcher
                │
                ├─ WhitelistMiddleware — проверка users в SQLite
                ├─ FSMTTLMiddleware — таймаут 30 мин, автоотмена
                │
                ├─ intake.py
                │    ├─ Голос → скачать → stt.py (stt_llm_lock) → текст
                │    ├─ llm.py (stt_llm_lock) → {product_type, params, missing, client}
                │    ├─ FSM: уточняющие вопросы по missing (max 3 попытки)
                │    ├─ contacts.py → найти/создать клиента (inline Да/Нет)
                │    ├─ excel.py (excel_lock, 90s timeout) → PDF с объектом в заголовке и датой поставки в п.11
                │    ├─ sheets.py → белая ячейка КП + серая ячейка следующего шага
                │    └─ yougile.py → карточка продукта
                │
                ├─ digest.py — callbacks от inline-кнопок дайджеста → sheets.py
                ├─ admin.py — /adduser /removeuser /listusers /recover
                └─ reports.py — /report → reporting.py → text отчёт

APScheduler (UTC+10):
  Mon-Fri 09:00 → send_morning_digest (digest.py → sheets.py → DIGEST_CHAT_ID)
  Mon-Fri 18:00 → send_daily_report (reporting.py → ADMIN_TELEGRAM_ID)
  Fri 18:00     → send_weekly_report
  last day 18:00→ send_monthly_report
```

### Shared resources

| Resource | Owner | Consumers | Instance count |
|----------|-------|-----------|---------------|
| `stt_llm_lock` (asyncio.Lock) | `locks.py` | `stt.py`, `llm.py` | 1 (singleton) |
| `excel_lock` (asyncio.Lock) | `locks.py` | `excel.py` | 1 (singleton) |
| `WhisperModel` | `stt.py` | `stt.py` | 1 (загружается при старте) |
| SQLite connection | `db.py` | все handlers + services | 1 (aiosqlite pool) |
| `aiohttp.ClientSession` | `yougile.py` | `yougile.py` | 1 (создаётся при старте) |

## Decisions

### Decision 1: два asyncio.Lock вместо единой очереди
**Decision:** `stt_llm_lock` для инференса, `excel_lock` для COM — раздельно.  
**Rationale:** STT/LLM и Excel — независимые узкие места; разные блокировки позволяют Google Sheets и YouGile работать параллельно, пока занят только Excel.  
**Alternatives considered:** единая глобальная блокировка — проще, но сериализует слишком много; task queue (Celery/RQ) — избыточно для одного сервера.

### Decision 2: xlwings COM в run_in_executor + asyncio.wait_for
**Decision:** `loop.run_in_executor(None, excel_func)` с `asyncio.wait_for(timeout=90)`, при TimeoutError — `taskkill /f /im excel.exe`.  
**Rationale:** COM-вызовы синхронны и блокирующие; executor не блокирует event loop; 90 с — достаточный запас для формульного пересчёта и PDF-экспорта.  
**Alternatives considered:** subprocess + отдельный python-скрипт — дополнительная сложность без выгоды.

### Decision 3: Google Sheets только через userEnteredFormat (прямой API)
**Decision:** Все ячейки красятся через `batchUpdate` с `userEnteredFormat.backgroundColor`, условное форматирование не используется.  
**Rationale:** Условное форматирование нельзя надёжно считать обратно через API; прямое форматирование всегда читаемо через `sheets.get(fields="sheets.data.rowData.values.userEnteredFormat")`.  
**Alternatives considered:** Conditional formatting — риск расхождения при чтении.

### Decision 4: MemoryStorage для FSM (не Redis)
**Decision:** aiogram MemoryStorage — хранение состояний в памяти процесса.  
**Rationale:** Бот работает как единый процесс на Windows; Redis — избыточная зависимость; при перезапуске бота активные FSM-сессии корректно сбрасываются (пользователь получит сообщение о таймауте при следующем сообщении).  
**Alternatives considered:** Redis — нужен при горизонтальном масштабировании, которого нет.

### Decision 5: нестандартный тип продукта
**Decision:** Если LLM не распознал тип продукта — фиксировать как нестандартный запрос (product_type=NULL), уведомить сотрудника, включать в дайджест и отчёт.  
**Rationale:** Пользовательский спек явно указывает: нестандартные запросы не поддерживаются Excel-калькулятором, но должны попасть в аналитику.

## Data Models

```sql
-- Авторизованные пользователи (whitelist)
CREATE TABLE IF NOT EXISTS users (
    telegram_id INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL,
    added_at    TEXT    NOT NULL   -- ISO-8601
);

-- Книжка клиентов
CREATE TABLE IF NOT EXISTS contacts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    phone      TEXT,
    created_at TEXT    NOT NULL
);

-- Журнал заявок (для отчётности)
CREATE TABLE IF NOT EXISTS requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    product_type TEXT,             -- NULL = нестандартный / не определён
    status       TEXT    NOT NULL, -- completed | cancelled_manual | cancelled_timeout | error
    error_type   TEXT,             -- excel | sheets | yougile | stt | llm | NULL
    started_at   TEXT    NOT NULL,
    completed_at TEXT,
    contact_id   INTEGER
);

-- Журнал сбоев (для /recover)
CREATE TABLE IF NOT EXISTS failures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    request_id  INTEGER,
    error_type  TEXT    NOT NULL,
    notified_at TEXT    NOT NULL,
    recovered   INTEGER NOT NULL DEFAULT 0   -- 0 | 1
);
```

**FSM data (MemoryStorage, ключ = user_id):**
```python
{
    "request_id":        int,      # ID записи в requests
    "product_type":      str,      # определённый тип продукта
    "params":            dict,     # заполненные параметры
    "missing":           list[str],# оставшиеся незаполненные параметры
    "retry_counts":      dict,     # {param: count} — счётчик попыток уточнения
    "drawing_path":      str,      # путь к сохранённому чертежу (или None)
    "contact_id":        int,      # ID клиента из SQLite
    "state_updated_at":  float,    # unix timestamp последнего обновления
}
```

## Dependencies

### New packages
- `aiogram==3.x` — Telegram bot framework с FSM и middleware
- `faster-whisper` — локальный STT (CPU-режим)
- `ollama` — Python-клиент для Ollama HTTP API
- `xlwings` — Excel COM-автоматизация (только Windows)
- `google-api-python-client` + `google-auth` — Google Sheets API v4
- `aiohttp` — HTTP-клиент для YouGile REST API
- `aiosqlite` — асинхронный SQLite
- `apscheduler==3.x` — планировщик (AsyncIOScheduler)
- `pydantic-settings` — загрузка .env в типизированный объект
- `pytest` + `pytest-asyncio` — unit-тесты

### Using existing (from project)
- Python stdlib: `asyncio`, `os`, `datetime`, `logging`

## Testing Strategy

**Feature size:** L

### Unit tests
- `test_llm_mapping.py`: каждый продукт имеет PARAM_MAP, все обязательные параметры присутствуют; мок Ollama → парсинг JSON ответа
- `test_date_parsing.py`: +3/+7/+14 дня от фиксированной даты, парсинг DD.MM.YYYY, невалидный ввод → None
- `test_sheets_colors.py`: RGB-константы COLOR_WHITE, COLOR_GRAY, COLOR_GREEN соответствуют спеку

### Integration tests
None — Excel COM и внешние API мокируются; реальные интеграции проверяются вручную.

### E2E tests
Ручная проверка: отправить тестовую голосовую заявку → проверить PDF, строку в Sheets, карточку в YouGile.

## Agent Verification Plan

### Verification approach
Smoke-проверки после каждой задачи — через Telegram (запустить бота локально, отправить тестовое сообщение). БД проверяется через `sqlite3 data/contacts.db "SELECT * FROM requests"`. Google Sheets — визуальный осмотр ячейки в браузере. YouGile — через веб-интерфейс.

### Tools required
- Bash (sqlite3, python -m pytest)
- Telegram (ручная отправка через личный аккаунт)

## Risks

| Risk | Mitigation |
|------|-----------|
| Excel COM зависает на длинных файлах | asyncio.wait_for 90s → taskkill excel.exe → уведомление |
| Ollama не запущена при старте бота | Health-check при инициализации, сообщение в лог + admin |
| Google Sheets rate limit (60 req/min) | Не критично при текущем объёме; batch-запросы там где возможно |
| Частичный сбой (Sheets OK, YouGile упал) | Лог в failures, кнопка "🔄 Повторить незавершённые шаги" |
| 8 GB RAM при параллельных STT+LLM | stt_llm_lock: очередь с уведомлением, таймаут 5 мин |

## User-Spec Deviations

None

## Acceptance Criteria

- [ ] Бот отвечает на `/start` авторизованным пользователям, отклоняет неавторизованных
- [ ] Голосовое сообщение транскрибируется, параметры извлекаются, недостающие уточняются
- [ ] Excel заполняется, PDF генерируется и отправляется сотруднику
- [ ] В строке «Коммерческое предложение» в PDF указан объект
- [ ] После блока хранения в PDF присутствует пункт `11` с желаемой датой поставки на объект
- [ ] Строка в Google Sheets получает белую ячейку (КП) и серую (следующий шаг)
- [ ] Карточка появляется в YouGile в правильной колонке
- [ ] При сбое любой внешней системы сотрудник и admin получают уведомление
- [ ] `/recover` уведомляет всех пользователей с незакрытыми ошибками за последние 2 часа
- [ ] Утренний дайджест отправляется в группу Пн–Пт в 09:00 UTC+10
- [ ] Отчёт за период доступен по команде `/report DD.MM.YYYY DD.MM.YYYY`
- [ ] Отмены (ручные и по таймауту) фиксируются в отчёте с типом продукта
- [ ] Unit-тесты проходят: `pytest tests/`

## Implementation Tasks

### Wave 1 — Основа (независимые)

#### Task 1: Конфигурация и SQLite
- **Description:** Создать `bot/config.py` (pydantic-settings, все переменные из .env) и `bot/db.py` (aiosqlite, инициализация всех 4 таблиц: users, contacts, requests, failures). Результат: `from bot.config import config` и `await db.init()` работают без ошибок.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor
- **Verify-smoke:** `python -c "from bot.config import config; print(config.BOT_TOKEN[:5])"`
- **Files to modify:** `bot/config.py`, `bot/db.py`
- **Files to read:** `.env.example`

#### Task 2: Блокировки и FSM-состояния
- **Description:** Создать `bot/locks.py` (stt_llm_lock, excel_lock) и `bot/states.py` (IntakeForm, DigestCallback). Результат: все состояния импортируются без ошибок.
- **Skill:** code-writing
- **Reviewers:** code-reviewer
- **Verify-smoke:** `python -c "from bot.states import IntakeForm; print(IntakeForm.waiting_product_type)"`
- **Files to modify:** `bot/locks.py`, `bot/states.py`

#### Task 3: STT-сервис
- **Description:** Создать `bot/services/stt.py`. WhisperModel загружается один раз при импорте. Функция `transcribe(audio_path: str) -> str` запускает faster-whisper в `run_in_executor` под `stt_llm_lock`. Результат: транскрипция тестового аудио возвращает непустую строку.
- **Skill:** code-writing
- **Reviewers:** code-reviewer
- **Verify-smoke:** `python -c "import asyncio; from bot.services.stt import transcribe; print(asyncio.run(transcribe('test.ogg')))"` (при наличии test.ogg)
- **Files to modify:** `bot/services/stt.py`
- **Files to read:** `bot/locks.py`

#### Task 4: LLM-сервис
- **Description:** Создать `bot/services/llm.py`. Функция `extract_params(text, product_type) -> dict` отправляет запрос в Ollama, парсит JSON с полями `{product_type, params, missing, client_name, client_phone, object_name, quantity, delivery_date, delivery_city}`. Для перехода к расчёту обязательны `client_name`, `object_name`, `quantity`, `delivery_date`, `delivery_city` и продуктовые параметры; `client_phone` остаётся опциональным. PARAM_MAP — статический словарь всех 5 продуктов и их ячеек. Запускается под `stt_llm_lock`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, test-reviewer
- **Verify-smoke:** запустить `pytest tests/test_llm_mapping.py`
- **Files to modify:** `bot/services/llm.py`, `tests/test_llm_mapping.py`
- **Files to read:** `bot/locks.py`, `.claude/skills/project-knowledge/references/patterns.md`

#### Task 5: Excel COM-сервис
- **Description:** Создать `bot/services/excel.py`. Функция `fill_and_export(product_type, params, drawing_path, output_pdf, order_meta=None) -> None` под `excel_lock`. Открывает нужный xlsx, заполняет ячейки по PARAM_MAP, вставляет чертёж в МЕСТО_ЧЕРТЕЖА (если есть), дописывает в КП строку `Коммерческое предложение. Объект "<OBJECT_NAME>"` и после блока хранения добавляет пункт `11` с желаемой датой поставки, затем экспортирует PDF. Таймаут 90 с через `asyncio.wait_for`, при TimeoutError — `taskkill /f /im excel.exe`. Файл не сохраняется (только PDF).
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor
- **Verify-smoke:** Ручная проверка — запустить тест с реальным xlsx, убедиться что PDF создан в `data/temp/`
- **Files to modify:** `bot/services/excel.py`
- **Files to read:** `bot/locks.py`, `bot/services/llm.py`

#### Task 6: Google Sheets-сервис
- **Description:** Создать `bot/services/sheets.py`. Функции: `write_kp_date`, `write_next_step_date`, `mark_done`, `get_digest_rows`. Цветовое кодирование через `userEnteredFormat` (белый/серый/зелёный). Авторизация через service account JSON. Запросы через `google-api-python-client`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor, test-reviewer
- **Verify-smoke:** запустить `pytest tests/test_sheets_colors.py`
- **Files to modify:** `bot/services/sheets.py`, `tests/test_sheets_colors.py`
- **Files to read:** `.claude/skills/project-knowledge/references/patterns.md`

#### Task 7: YouGile-сервис
- **Description:** Создать `bot/services/yougile.py`. Функции `create_card` и `create_manager_task` через aiohttp. COLUMN_MAP — статический словарь UUID колонок; `Ограждения для незадымляемых переходов` размещаются в той же операционной колонке, что и балконные ограждения. КП и чертёж загружаются в карточку как файлы; во вкладку `Описание` добавляются только строки с названиями документов (`КП: <filename>`, `Чертёж: <filename>`), без raw URL, скрытых ссылок и HTML-ссылок. MANAGER_BOARD_ID = `ec7be52f-4133-4e3a-9af0-ba8007afce85`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor
- **Files to modify:** `bot/services/yougile.py`
- **Files to read:** `.claude/skills/project-knowledge/references/patterns.md`

#### Task 8: Contacts-сервис и Reporting
- **Description:** Создать `bot/services/contacts.py` (search по LIKE, create) и `bot/services/reporting.py` (generate_report(date_from, date_to) → форматированная строка с эмодзи-символами по шаблону из user-spec). Создать `tests/test_date_parsing.py`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, test-reviewer
- **Verify-smoke:** `pytest tests/test_date_parsing.py`
- **Files to modify:** `bot/services/contacts.py`, `bot/services/reporting.py`, `tests/test_date_parsing.py`
- **Files to read:** `bot/db.py`

### Wave 2 — Middleware и handlers (зависит от Wave 1)

#### Task 9: Middleware (Whitelist + FSM TTL)
- **Description:** Создать `bot/middleware.py`. `WhitelistMiddleware`: пропускает ADMIN_TELEGRAM_ID и пользователей из users; остальным — "Нет доступа." `FSMTTLMiddleware`: при state_updated_at > 30 мин — очищает FSM, фиксирует `cancelled_timeout` в requests, отправляет "Время ожидания истекло, заявка отменена. Начните снова."
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor
- **Files to modify:** `bot/middleware.py`
- **Files to read:** `bot/db.py`, `bot/states.py`, `bot/config.py`

#### Task 10: Handler приёма заявки
- **Description:** Создать `bot/handlers/intake.py`. Полный поток: голос/текст → STT → LLM → сгруппированные уточнения (FSM) по обязательным полям (`object_name`, `client_name/company_name`, `quantity`, `delivery_date`, `delivery_city`, продуктовые параметры) → поиск клиента (inline Да/Нет) → для балконов подтверждение дефолтов высоты/цвета → Excel → PDF → Sheets (белая ячейка) → YouGile → выбор даты (inline +3/+7/+14/своя) → Sheets (серая ячейка). `client_phone` не блокирует расчёт и собирается только по решению менеджера. Ошибки каждого шага: notify employee + admin + log failure + кнопка "🔄 Повторить". /cancel — фиксировать `cancelled_manual`. Pending-состояние для чертежа без текста.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, test-reviewer
- **Verify-smoke:** Ручная проверка через Telegram — отправить текстовую заявку, убедиться что PDF пришёл, строка в Sheets обновилась.
- **Verify-user:** Проверить PDF визуально — параметры корректны, чертёж вставлен (если был).
- **Files to modify:** `bot/handlers/intake.py`
- **Files to read:** `bot/states.py`, `bot/services/stt.py`, `bot/services/llm.py`, `bot/services/excel.py`, `bot/services/sheets.py`, `bot/services/yougile.py`, `bot/services/contacts.py`, `bot/db.py`

#### Task 11: Handler дайджеста
- **Description:** Создать `bot/handlers/digest.py`. Функция `send_morning_digest()` — читает `get_digest_rows()`, формирует сообщение с 3 секциями (просрочено/сегодня/без плана), отправляет в DIGEST_CHAT_ID. Callback-обработчики: ✅ Выполнено → `mark_done`, 📅 Перенести → FSM новая дата → `write_next_step_date`, 📅 Назначить → FSM тип+дата → `write_next_step_date`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer
- **Verify-smoke:** Ручная проверка — вызвать `send_morning_digest()` вручную, проверить что сообщение пришло в группу с правильными кнопками.
- **Files to modify:** `bot/handlers/digest.py`
- **Files to read:** `bot/services/sheets.py`, `bot/states.py`, `bot/config.py`

#### Task 12: Handler администратора и отчётов
- **Description:** Создать `bot/handlers/admin.py` (/adduser, /removeuser, /listusers, /recover) и `bot/handlers/reports.py` (/report DD.MM.YYYY DD.MM.YYYY). Все команды доступны только ADMIN_TELEGRAM_ID. /recover: получить failures за последние 2 часа, mark_recovered, отправить уведомления пользователям.
- **Skill:** code-writing
- **Reviewers:** code-reviewer, security-auditor
- **Verify-smoke:** `/adduser 12345 Тест`, `/listusers` → Тест в списке, `/removeuser 12345` → удалён.
- **Files to modify:** `bot/handlers/admin.py`, `bot/handlers/reports.py`
- **Files to read:** `bot/db.py`, `bot/services/reporting.py`, `bot/config.py`

### Wave 3 — Сборка (зависит от Wave 2)

#### Task 13: Планировщик и main.py
- **Description:** Создать `bot/scheduler.py` (AsyncIOScheduler, UTC+10: дайджест Пн-Пт 09:00, ежедневный отчёт Пн-Пт 18:00, недельный Пт 18:00, месячный last day 18:00). Создать `bot/main.py`: инициализация бота, dispatcher, регистрация middleware и роутеров, запуск scheduler, polling. Создать `requirements.txt` и `.env.example`.
- **Skill:** code-writing
- **Reviewers:** code-reviewer
- **Verify-smoke:** `python bot/main.py` → бот запускается, `/start` — ответ от бота.
- **Files to modify:** `bot/scheduler.py`, `bot/main.py`, `requirements.txt`, `.env.example`
- **Files to read:** все handlers и services

### Audit Wave

#### Task 14: Code Audit
- **Description:** Full-feature code quality audit. Читать все созданные/изменённые файлы: bot/*.py, bot/handlers/*.py, bot/services/*.py, tests/*.py. Проверить: инициализация singleton-ресурсов (locks, WhisperModel, aiohttp.Session), соответствие паттернам из patterns.md (блокировки, COM в executor, цветовое кодирование), отсутствие гонок при параллельных пользователях. Написать отчёт.
- **Skill:** code-reviewing
- **Reviewers:** none

#### Task 15: Security Audit
- **Description:** Full-feature security audit. Читать все файлы фичи. Анализировать: хранение секретов (BOT_TOKEN, API-ключи не в коде), whitelist-проверка не обходится, SQL-запросы через параметризацию (не f-string), пути к файлам не выходят за пределы DATA_DIR и CALCULATORS_DIR. Написать отчёт.
- **Skill:** security-auditor
- **Reviewers:** none

#### Task 16: Test Audit
- **Description:** Full-feature test quality audit. Читать tests/*.py. Проверить: покрытие критической логики (PARAM_MAP, парсинг дат, цвета), assert-ы осмысленны, нет тестов которые всегда зелёные. Написать отчёт.
- **Skill:** test-master
- **Reviewers:** none

### Final Wave

#### Task 17: Pre-deploy QA
- **Description:** Acceptance testing: `pytest tests/` должен пройти. Ручная проверка всех AC из tech-spec: отправить голосовую заявку, текстовую заявку, заявку с чертежом, нестандартный запрос. Проверить PDF, Sheets, YouGile. Отдельно проверить, что без `object_name`, `client_name/company_name`, `delivery_date` и `delivery_city` бот не пускает заявку в расчёт. Проверить, что в PDF видны объект в строке `Коммерческое предложение` и пункт `11` с датой поставки. Проверить, что YouGile-карточка содержит загруженные документы и что во вкладке `Описание` нет raw URL/HTML-ссылок. Проверить дайджест, /recover, /report. Проверить что неавторизованный пользователь получает "Нет доступа".
- **Skill:** pre-deploy-qa
- **Reviewers:** none

#### Task 18: Post-deploy verification
- **Description:** После запуска `python bot/main.py` на целевой машине:
  - Отправить `/start` с admin-аккаунта → ответ бота
  - `/adduser <test_id> Тест` → подтверждение
  - Отправить тестовую заявку → PDF пришёл
  - Убедиться, что в PDF есть объект в строке `Коммерческое предложение`
  - Убедиться, что в PDF после хранения есть пункт `11` с датой поставки
  - Проверить строку в Google Sheets
  - `/listusers` → список
  - `/removeuser <test_id>` → удалён
  - Дождаться дайджеста или вызвать вручную
  Tools: Telegram (личный аккаунт), браузер (Google Sheets, YouGile)
- **Skill:** post-deploy-qa
- **Reviewers:** none
