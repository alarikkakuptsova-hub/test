# История запуска бота — Фаза 1 (МОП)

Зафиксированы все успешные действия, которые привели к рабочему Telegram-боту в папке `d:\ИИшенка\Мультиагент`.

---

## Стек

| Компонент      | Решение                                    |
|----------------|--------------------------------------------|
| Язык           | Python 3.14                                |
| Telegram API   | aiogram 3.x (polling)                      |
| БД             | SQLite + aiosqlite                         |
| Конфиг         | pydantic-settings (`.env`)                 |
| Планировщик    | APScheduler 3.x (Asia/Vladivostok)        |
| STT            | faster-whisper (`small`)                   |
| LLM            | Ollama (локальный)                         |
| Excel          | xlwings                                    |
| Google Sheets  | google-api-python-client                   |
| YouGile        | httpx (REST API)                           |
| Тесты          | pytest + pytest-asyncio                    |

---

## Структура проекта

```
d:\ИИшенка\Мультиагент\
├── bot/
│   ├── config.py          — настройки (pydantic-settings)
│   ├── db.py              — SQLite: users, contacts, requests, failures
│   ├── main.py            — точка входа, Dispatcher, polling
│   ├── middleware.py      — WhitelistMiddleware, FSMTTLMiddleware
│   ├── scheduler.py       — APScheduler (дайджест, отчёты)
│   ├── states.py          — FSM-группы (IntakeState, ReportState)
│   ├── locks.py           — блокировки параллельных заявок
│   ├── handlers/
│   │   ├── admin.py       — /adduser, /removeuser, /listusers, /recover
│   │   ├── reports.py     — /report с inline-клавиатурой периода
│   │   ├── intake.py      — FSM приёма заявки (голос/текст → КП)
│   │   └── digest.py      — утренний дайджест Google Sheets
│   └── services/
│       ├── contacts.py    — поиск контакта в БД
│       ├── reporting.py   — генерация текстового отчёта
│       ├── sheets.py      — запись в Google Sheets (KP, mark done, digest)
│       ├── llm.py         — разбор заявки через Ollama
│       ├── stt.py         — распознавание голоса (faster-whisper)
│       ├── excel.py       — расчёт через xlwings
│       └── yougile.py     — создание карточки YouGile
├── tests/
│   ├── test_db.py
│   ├── test_date_parsing.py
│   ├── test_sheets_colors.py
│   └── test_admin_commands.py
├── data/                  — БД и временные файлы (gitignore)
├── .env                   — секреты (только локально, в gitignore)
├── .env.example           — шаблон переменных
└── requirements.txt
```

---

## Что было реализовано по задачам

### Инфраструктура (задачи 1–5)

**Задача 1 — Конфиг (`bot/config.py`)**
- `pydantic-settings BaseSettings` читает `.env` и `.env.example`
- Обязательные поля: `BOT_TOKEN`, `ADMIN_TELEGRAM_ID`, `DIGEST_CHAT_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON`, `GOOGLE_SHEETS_ID`, `YOUGILE_API_KEY`, `CALCULATORS_DIR`, `DATA_DIR`
- Опциональные: `OLLAMA_BASE_URL`, `WHISPER_MODEL`, `DIGEST_TIME`

**Задача 2 — База данных (`bot/db.py`)**
- 4 таблицы: `users`, `contacts`, `requests`, `failures`
- CRUD-операции для каждой таблицы
- `init()` для продакшна, `init_memory()` для тестов, `close()`
- Хранит локальное время (не UTC) — важно для корректной фильтрации по дате

**Задача 3 — Middleware (`bot/middleware.py`)**
- `WhitelistMiddleware` — блокирует всех, кто не в таблице `users` и не является администратором
- `FSMTTLMiddleware` — сбрасывает FSM-состояние после 15 минут неактивности

**Задача 4 — Планировщик (`bot/scheduler.py`)**
- `AsyncIOScheduler` с таймзоной `Asia/Vladivostok`
- `morning_digest` — Пн–Пт 09:00 (утренний дайджест Google Sheets)
- `daily_report` — Пн–Пт 18:00 (отчёт за день)
- `weekly_report` — Пт 18:00 (отчёт за неделю)
- `monthly_report` — последний день месяца 18:00 (отчёт за месяц)

**Задача 5 — Точка входа (`bot/main.py`)**
- Создаёт `Bot`, `Dispatcher`, регистрирует middleware и роутеры
- Команды меню: базовый набор для всех + расширенный для администратора (через `BotCommandScopeChat`)
- `finally`-блок для корректного завершения scheduler и сессий

### Приём заявки (задачи 6–12)

**Задача 6 — FSM-состояния (`bot/states.py`)**
- `IntakeState` — шаги приёма заявки: `waiting_input`, `waiting_contact_confirm`, `waiting_kp_date`, `waiting_done_confirm`
- `ReportState` — ввод дат произвольного периода: `waiting_dates`

**Задача 7 — STT (`bot/services/stt.py`)**
- `transcribe(file_path)` — распознаёт аудио через faster-whisper
- Модель `small`, язык `ru`

**Задача 8 — LLM-парсер (`bot/services/llm.py`)**
- `parse_request(text)` — разбирает текст заявки через Ollama
- Возвращает структурированный объект: `client_name`, `phone`, `product_type`, `comment`

**Задача 9 — Контакты (`bot/services/contacts.py`)**
- `search_contact(query)` — ищет контакт в БД по подстроке имени
- `save_contact(name, phone)` — сохраняет новый контакт

**Задача 10 — Excel-расчёт (`bot/services/excel.py`)**
- `calculate(product_type, params)` — открывает нужный Excel-калькулятор через xlwings
- Подставляет параметры, считывает результат, закрывает файл
- Использует блокировку из `bot/locks.py` — один расчёт за раз

**Задача 11 — Google Sheets (`bot/services/sheets.py`)**
- `write_kp_date(client_name, product_type)` — записывает строку КП в таблицу, фон — белый
- `mark_done(spreadsheet_row, sheet_index)` — помечает строку зелёным
- `get_digest_rows()` — читает строки для утреннего дайджеста: просроченные, на сегодня, без даты
- Константы цветов: `COLOR_WHITE`, `COLOR_GRAY`, `COLOR_GREEN`

**Задача 12 — YouGile (`bot/services/yougile.py`)**
- `create_card(title, description, column_id)` — создаёт карточку в YouGile через REST API
- Использует `httpx.AsyncClient` с закрытием сессии при shutdown

### Admin и отчёты (задачи 13–17)

**Задача 13 — Приём заявки FSM-хэндлер (`bot/handlers/intake.py`)**
- Принимает голос или текст → STT → LLM → сохраняет заявку в БД
- Показывает распознанные данные, спрашивает подтверждение контакта
- После подтверждения: Excel-расчёт → PDF → запись в Google Sheets → карточка YouGile
- При ошибке: записывает failure в БД, сообщает пользователю

**Задача 14 — Дайджест (`bot/handlers/digest.py`)**
- `send_morning_digest(bot)` — формирует и отправляет в `DIGEST_CHAT_ID` дайджест из Google Sheets
- Три секции: «Просроченные», «На сегодня», «Без даты»

**Задача 15 — Админ-команды (`bot/handlers/admin.py`)**
- `/adduser <id> <имя>` — добавляет пользователя в whitelist
- `/removeuser <id>` — удаляет из whitelist
- `/listusers` — список с именами и ID
- `/recover` — находит неустранённые failures за последние 2 часа, уведомляет пользователей

**Задача 16 — Отчёт (`bot/handlers/reports.py`)**
- `/report` → inline-клавиатура с 4 кнопками: Сегодня / Эта неделя / Этот месяц / Произвольный период
- При нажатии кнопки: генерирует и отправляет текстовый отчёт
- «Произвольный период»: переходит в `ReportState.waiting_dates`, принимает две даты форматом `ДД.ММ.ГГГГ ДД.ММ.ГГГГ`

**Задача 17 — Генерация отчёта (`bot/services/reporting.py`)**
- `generate_report(date_from, date_to)` — формирует текст отчёта по данным из БД
- `parse_date_str(s)` — парсит `ДД.ММ.ГГГГ` → `date | None`
- `parse_relative_date(s, base)` — парсит `+N` → дата через N дней

---

## Исправления по результатам живого тестирования

### Сообщения об ошибках (UX)

**Проблема:** `/adduser` и `/removeuser` выводили непонятные подсказки без конкретного примера.

**Исправление:**
```python
# было
ADDUSER_USAGE_TEXT = "❌ Использование: /adduser <telegram_id> <имя>"

# стало
ADDUSER_USAGE_TEXT = "❌ Укажите ID и имя одной строкой:\n/adduser 123456789 Иван Иванов"
REMOVEUSER_USAGE_TEXT = "❌ Укажите ID пользователя:\n/removeuser 123456789"
```

### Ошибка UTC/местное время (баг в db.py)

**Проблема:** `_utc_now()` сохранял UTC-время (`2026-04-28T23:xx:xx+00:00`), а фильтрация в `get_requests_for_report` использовала локальные даты. В UTC+10 до 14:00 местного время UTC — ещё предыдущий день → записи не попадали в фильтр → отчёт показывал 0 заявок.

**Исправление в `bot/db.py`:**
```python
# было
from datetime import UTC, datetime
def _utc_now() -> str:
    return datetime.now(UTC).isoformat()

# стало
from datetime import datetime
def _utc_now() -> str:
    return datetime.now().isoformat()  # локальное наивное время
```

### Инлайн-клавиатура для /report

**Проблема:** `/report 01.04.2026 30.04.2026` — неудобно, пользователь видел ошибку формата.

**Исправление:** полная переработка `bot/handlers/reports.py` — вместо парсинга аргументов команды реализованы inline-кнопки с FSM для произвольного периода (описано в задаче 16 выше).

---

## Результаты тестирования

61 тест, все прошли:

| Файл                        | Тестирует                                              |
|-----------------------------|--------------------------------------------------------|
| `test_db.py`                | whitelist, lifecycle заявок, failure/recovery          |
| `test_date_parsing.py`      | парсинг дат, поиск контакта, формат отчёта             |
| `test_sheets_colors.py`     | цвета ячеек, запись КП, mark done, digest grouping     |
| `test_admin_commands.py`    | adduser/removeuser, recover, listusers, report inline  |

Запуск тестов:
```
pytest tests/
```

---

## Как запустить бота

### Предварительные требования

1. Заполнить `.env` (создать из `.env.example`):
   ```
   BOT_TOKEN=...
   ADMIN_TELEGRAM_ID=...
   DIGEST_CHAT_ID=...
   GOOGLE_SERVICE_ACCOUNT_JSON=...
   GOOGLE_SHEETS_ID=...
   YOUGILE_API_KEY=...
   CALCULATORS_DIR=d:\ИИшенка\Мультиагент\calculators
   DATA_DIR=d:\ИИшенка\Мультиагент\data
   ```

2. Установить зависимости:
   ```
   python -m pip install -r requirements.txt
   ```

3. Запустить Ollama локально (для разбора заявок):
   ```
   ollama serve
   ```

### Запуск

```
python -m bot.main
```

### Признаки успешного старта

- Нет исключений при старте
- В консоли: `INFO:apscheduler.scheduler:Scheduler started`
- В консоли: `INFO:aiogram.dispatcher.dispatcher:Start polling`
- В папке `data/` появился файл `contacts.db`
- В Telegram: `/start` от администратора → ответ бота

### Проверка в Telegram

| Команда | Ожидаемый результат |
|---------|---------------------|
| `/start` | «Бот запущен. Можно отправлять заявку.» |
| `/listusers` | Список пользователей (только администратор) |
| `/adduser 100 Иван Иванов` | «✅ Пользователь добавлен: Иван Иванов» |
| `/removeuser 100` | «✅ Пользователь удалён» |
| `/report` | Инлайн-клавиатура: Сегодня / Эта неделя / Этот месяц / Произвольный период |
| `/recover` | Уведомляет пользователей о устранённых сбоях |
| Голосовое сообщение | STT → LLM → диалог подтверждения заявки |

---

## Что ещё не работает без внешних зависимостей

| Функция | Требует |
|---------|---------|
| Разбор заявок (текст/голос) | Ollama запущен локально |
| Excel-расчёт КП | xlwings + Excel на этой машине, `.xlsm`-калькуляторы в `calculators/` |
| Запись в Google Sheets | `GOOGLE_SERVICE_ACCOUNT_JSON` с доступом к таблице |
| Карточки YouGile | `YOUGILE_API_KEY` + настроенный проект |
| Утренний дайджест | Google Sheets + планировщик запущен |
