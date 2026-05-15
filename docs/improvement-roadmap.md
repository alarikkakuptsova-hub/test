# Archprodiz Bot — Roadmap улучшений

> Составлен: 2026-05-07
> Статус: утверждён

---

## Боли проекта сегодня

1. **Сбои при добавлении продукта** — новый продукт требует ручных правок в 5 местах. Пропустил одно — падение. Нет стандарта, нет проверки согласованности.

2. **LLM плохо распознаёт поля** — Qwen 7B одновременно извлекает 6 полей из русского текста. Город, клиент, дата поставки теряются или искажаются.

3. **Ручной контроль документации** — project-knowledge не обновляется автоматически после фичей, устаревает, следующая сессия начинается с неверного контекста.

4. **Нет QA-gate перед закрытием задачи** — acceptance criteria проверяются вручную. Регрессии на стыках модулей (LLM → Excel → Sheets → YouGile) не ловятся до dev.

5. **FSM растёт вручную** — `intake.py` накапливает `if _is_balcony_flow`, `if _is_railing_flow`. Каждый продукт усложняет хендлер.

6. **Поздние и непонятные ошибки** — Excel недоступен — узнаём после 5 минут ожидания LLM. Ошибки не категоризированы. Второй менеджер в очереди видит тишину.

7. **Нет восстановления после сбоя** — Excel упал в конце flow — менеджер начинает заново. LLM отработал впустую. Состояние не сохраняется.

8. **Нет видимости для бизнеса** — КП создаются, данные копятся, но нет места где видно сколько КП за неделю, по каким продуктам, какова конверсия.

---

## Архитектурные принципы

> **LLM обрабатывает только нечёткость входа. Вся маршрутизация, валидация и решения — детерминированы.**

> **Сначала делаем систему где ошибку невозможно незаметно внести руками. Потом даём агенту право генерировать.**

> **Меньше AI magic, больше проверяемой механики.**

---

## Ключевые контракты

### ExtractedField

```python
ExtractionReason = Literal[
    "missing", "ambiguous", "invalid_format",
    "llm_only", "default_applied", "conflict"
]

@dataclass
class ExtractedField:
    value: str | None
    source: Literal["regex", "llm", "user", "default"]
    validated: bool
    reason: ExtractionReason | None = None
```

### Policy table (отдельная функция, не метод)

```python
def should_confirm(field: ExtractedField, field_name: str, config: ProductConfig) -> bool: ...
```

| source | validated | field критичный | решение |
|---|---|---|---|
| regex | True | — | принять |
| user | True | — | принять |
| default | True | — | показать в сводке, не переспрашивать |
| llm | True | нет | принять |
| llm | True | да | подтвердить |
| any | False | — | переспросить |
| ambiguous | — | — | переспросить |
| conflict | — | — | переспросить |

Критичные поля (`delivery_date`, `client_name`) объявляются в `ProductConfig`.

### Extraction pipeline

```
raw text
  → deterministic_extract()   # regex, PARAM_PATTERNS, _extract_* функции
  → LLM fills missing          # только незаполненные поля
  → validate()                 # формат, парсинг, нормализация
  → policy table               # should_confirm по каждому полю
  → final params
```

Каждый этап логирует `source` + `reason` — видно где реально проваливается Qwen.

### ProductConfig

```python
@dataclass
class ProductConfig:
    product_id: str                        # snake_case ASCII, неизменяем — ключ везде
    display_name: str                      # меняется свободно, не используется как ключ
    version: int
    aliases: tuple[str, ...]
    historical_names: tuple[str, ...]      # заменяет LEGACY_PRODUCT_NAMES по модулям
    required_params: list[str]
    critical_fields: frozenset[str]        # policy table: llm+validated → confirm
    param_map: dict[str, tuple[str, str]]  # param → (sheet, cell)
    delivery_city_cell: tuple[str, str]
    yougile_column: str
    calculator_titles: tuple[str, ...]
    defaults: dict[str, Any]

    def __post_init__(self):
        self.validate()

    def validate(self):
        # структурная, без сети — запускается при импорте
        if not re.match(r'^[a-z][a-z0-9_]+$', self.product_id):
            raise ProductConfigError(f"product_id must be snake_case ASCII: {self.product_id!r}")
        if not self.required_params:
            raise ProductConfigError("required_params is empty")
        for p in self.required_params:
            if p not in self.param_map:
                raise ProductConfigError(f"required param '{p}' has no Excel mapping")
        conflicts = set(self.defaults) & set(self.required_params)
        if conflicts:
            raise ProductConfigError(f"defaults conflict with required_params: {conflicts}")

    def validate_external(self):
        # сетевые проверки — только в CI и health check, не при импорте
        ...
```

Registry-wide validation в CI:
- `product_id` уникален по всему реестру
- каждый `alias` принадлежит ровно одному продукту
- `historical_names` не пересекаются с `aliases` других продуктов

### Operation log (SQLite)

```sql
CREATE TABLE operation_log (
    request_id   TEXT NOT NULL,
    stage        TEXT NOT NULL,  -- 'sheets' | 'yougile' | 'excel' | 'pdf'
    status       TEXT NOT NULL,  -- 'completed' | 'failed' | 'skipped'
    external_id  TEXT,           -- sheets row id или yougile task id
    attempted_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP
);
```

Append-only. Resume смотрит сюда: какие `stage` для `request_id` ещё не `completed`.

Внешние write-операции возвращают: `created | updated | already_exists | skipped | failed`.

### Excel resilience pattern

```
preflight:        COM доступен
                  + файл продукта существует (из ProductConfig)
                  + файл не заблокирован другим процессом

checkpoint:       params сохранены в SQLite как draft (status='draft') + request_id
                  не частичный Excel — только validated params dict

execution guard:  retry + categorized failure вокруг COM-операции

resume:           если guard упал → предлагаем менеджеру продолжить с draft
```

Health check не обещает "Excel точно сработает" — только отсекает очевидную проблему до LLM.

---

## Волна 1 — Стабилизация

*Без рефакторинга. Точечные улучшения поверх текущей архитектуры.*

### 1.1 Excel resilience: preflight + checkpoint
- `excel.py` — `check_excel_available(product_config)`: COM + файл + lock
- `intake.py` — draft save в SQLite перед запуском Excel
- Пока без полного resume — только не теряем данные

### 1.2 Job-based очередь LLM/STT
- `locks.py` — состояния `queued | processing | failed | done | cancelled`
- Менеджер видит "Обрабатываю предыдущий запрос, вы следующий (~N мин)"

### 1.3 Deterministic extraction layer
- Явный пайплайн: `deterministic_extract → LLM fills missing → validate → final`
- Расширяем `_extract_delivery_city`, `_extract_delivery_date`, `_extract_client_name`
- Якорные слова добываем из `test_llm_mapping.py` через `code-researcher`
- LLM остаётся только продукт и специфические параметры

### 1.4 ExtractedField + policy table
- `llm.py` — все функции извлечения возвращают `ExtractedField`
- `intake.py` — `should_confirm()` по policy table вместо разрозненных проверок

### 1.5 Structured logs с `request_id`
```json
{
  "request_id": "...", "manager_id": "...", "product_id": "...",
  "stage": "llm|excel|sheets|yougile",
  "fields_found": [...], "fields_missing": [...],
  "duration_ms": 1234, "result": "success|failed|retry",
  "error_type": "excel_unavailable"
}
```
`request_id` создаётся в начале intake, сохраняется в FSM state.

### 1.6 Категоризация ошибок
- `middleware.py` — классифицирует: LLM / Excel / Sheets / YouGile
- Администратор видит категорию и частоту, не просто текст

### 1.7 Минимальный ProductRegistry
- `products/registry.py` — `product_id`, `display_name`, `aliases`, `param_map`, `delivery_city_cell`, `yougile_column`
- `llm.py`, `excel.py`, `yougile.py` читают отсюда
- Убирает правки в 5 местах — без полного рефакторинга FSM

### 1.8 Documentation hook
- `settings.json` — hook только на `products/`, `llm.py`, `intake.py`, `excel.py`, `yougile.py`
- Обновляет конкретные разделы `project-knowledge`, не всё подряд
- Требует review если менялись product contracts

---

## Волна 2 — Архитектурный фундамент

*Меняем структуру. Без волны 1 здесь нельзя — нужны structured logs и registry.*

### 2.1 Полный ProductConfig
- Добавляем `version`, `historical_names`, `critical_fields`, `defaults`, `calculator_titles`
- `__post_init__` валидирует структуру. `validate_external()` — для CI и health check
- Registry-wide validation: уникальность `product_id`, aliases, `historical_names`
- Все модули используют `product_id` как ключ — не `display_name`

### 2.2 Идемпотентность внешних операций
- Operation log в SQLite — `request_id + stage + status + external_id`
- Sheets: колонка `request_id`, перед append — lookup
- YouGile: SQLite mapping `request_id → yougile_task_id`, авторитетный источник
- Все write-операции возвращают `created | updated | already_exists | skipped | failed`

### 2.3 Contract tests
Для каждого `ProductConfig`:
- каждый `required_param` имеет Excel mapping
- каждый `alias` ведёт к одному продукту
- `defaults` не конфликтуют с `required_params`
- `historical_names` не пересекаются с aliases других продуктов
- LLM fixtures покрывают каждый `required_param`

### 2.4 FSM читает данные из ProductConfig
- `intake.py` — убираем хардкод продуктов. Поля, дефолты, вопросы — из конфига
- Routing rules (длина > 4000мм) пока остаются в коде — это бизнес-логика, не данные

### 2.5 E2E интеграционный тест
- Один тест: текст → LLM → params → Excel (mock) → Sheets (mock) → YouGile (mock) → КП
- Покрывает стыки между модулями — главный источник незамеченных регрессий

### 2.6 `llm-quality` агент
- `.claude/agents/llm-quality` — проектный агент
- Запускается после изменений в `llm.py` или `products/`
- Прогоняет fixtures по каждому продукту и полю, измеряет accuracy
- Блокирует коммит при регрессии
- Питается из structured logs — видит реальные паттерны провалов

### 2.7 `pre-deploy-qa` как обязательный gate
- Встроен в workflow — без прохождения acceptance criteria задача не закрывается

---

## Волна 3 — Автоматизация и масштабирование

*Строится поверх волны 2. Без ProductConfig schema и operation log здесь нет смысла.*

### 3.1 `/add-product` оркестратор
`.claude/agents/add-product` — запускается командой `/add-product <название>`.

```
интервью (7 блоков) → completeness-validator
→ scaffold генерирует ProductConfig + тесты
→ validate() + contract tests
→ reality-checker (файл калькулятора существует?)
→ llm-quality (LLM распознаёт новый продукт?)
→ documentation-reviewer (обновляет product-rules.md)
→ готовый коммит в dev
```

### 3.2 Полное восстановление после сбоя
- FSM state восстановим из SQLite draft при рестарте бота
- При следующем сообщении менеджера — предложение продолжить с draft
- Resume смотрит в operation_log: какие stage ещё не `completed`
- Excel preflight + checkpoint + execution guard + resume — полная цепочка

### 3.3 Авто-генерация тестов
- При создании нового `ProductConfig` — агент генерирует базовые fixtures
- Покрывает `test_llm_mapping.py` и `test_intake_logic.py`

### 3.4 `/stats` аналитика
- Для администратора: КП за период, топ продуктов, топ менеджеров
- Конверсия КП → Счёт+Договор из Sheets
- Строится на structured logs + operation_log

### 3.5 Dry-run режим
- `/dryrun` для администратора — полный intake flow без записи в Sheets / YouGile / Excel
- Тестирование нового продукта без побочных эффектов

### 3.6 Тест локальной модели
- Меняем одну строку в `.env`, прогоняем `llm-quality` на `mistral-nemo` или `gemma2:9b`
- Берём модель с лучшим результатом — без изменений в коде

### 3.7 Полный FSM из конфига
- После накопления опыта с ProductConfig — routing rules тоже переходят в конфиг
- `intake.py` перестаёт знать о конкретных продуктах полностью

### 3.8 Orchestrator Acceptance Gate
- Оркестратор читает `.claude/skills/INDEX.md` в начале задачи и выбирает skills
  по индексным карточкам, не открывая все полные тела подряд
- Для выбранных skills оркестратор читает полный `SKILL.md` и проверяет их
  acceptance criteria перед финальным ответом
- Каждый поток получает artifact manifest: локальные файлы, PDF, drawing,
  Sheets row/update, YouGile card/uploads и `operation_log` stages
- Финальный статус задачи один из: `needs_rework`, `blocked`,
  `manual_required`, `accepted`
- Rework loop обязателен:

```text
done by executor -> checked by orchestrator -> not accepted -> rework
-> checked again -> accepted or blocked
```

- QA report включает selected skills, verification evidence, warnings и blockers
- `scripts/orchestrator_gate.py` делает этот слой исполняемым: запускает
  `product_orchestrator.py --all` и целевые регрессии по delivery city,
  отменённым drafts, manager-facing success captions и повторным иллюстрациям
  перед полным pre-deploy прогоном
- Успешные повторяемые находки сначала попадают в project patterns/decisions,
  затем повышаются до skill contract, когда становятся обязательным поведением
- Human review нужен для business/product decisions, а не как первая линия
  технической проверки артефактов

---

## Сводная таблица

| # | Улучшение | Боль | Усилие | Волна |
|---|---|---|---|---|
| 1.1 | Excel resilience: preflight + checkpoint | Поздние ошибки, потеря данных | М | 1 |
| 1.2 | Job-based очередь LLM/STT | Ощущение зависания | М | 1 |
| 1.3 | Deterministic extraction layer | LLM не распознаёт поля | М | 1 |
| 1.4 | ExtractedField + policy table | LLM решения непредсказуемы | М | 1 |
| 1.5 | Structured logs с request_id | Нет данных для отладки | М | 1 |
| 1.6 | Категоризация ошибок | Непонятно что сломалось | М | 1 |
| 1.7 | Минимальный ProductRegistry | Сбои при новом продукте | М | 1 |
| 1.8 | Documentation hook | Ручной контроль доков | М | 1 |
| 2.1 | Полный ProductConfig + валидация | Несогласованность данных | С | 2 |
| 2.2 | Идемпотентность + operation log | Дубли при retry | С | 2 |
| 2.3 | Contract tests | "Забыл одно место" | М | 2 |
| 2.4 | FSM из ProductConfig (данные) | Масштабирование intake | С | 2 |
| 2.5 | E2E интеграционный тест | Регрессии на стыках | С | 2 |
| 2.6 | `llm-quality` агент | Регрессии LLM | С | 2 |
| 2.7 | `pre-deploy-qa` gate | Ручной QA | М | 2 |
| 3.1 | `/add-product` оркестратор | Скорость добавления | С | 3 |
| 3.2 | Полное восстановление после сбоя | Дорогие сбои | Б | 3 |
| 3.3 | Авто-генерация тестов | Ручной труд | С | 3 |
| 3.4 | `/stats` аналитика | Нет видимости | М | 3 |
| 3.5 | Dry-run режим | Тестирование продуктов | М | 3 |
| 3.6 | Тест локальной модели | LLM не распознаёт поля | М | 3 |
| 3.7 | Полный FSM из конфига | Масштабирование intake | Б | 3 |
| 3.8 | Orchestrator Acceptance Gate | Нет владельца финальной приёмки | С | 3 |

*М — малое, С — среднее, Б — большое*

---

## Архитектурная карта зависимостей

```
product_id (неизменяем, snake_case ASCII)
    │
    ▼
ProductConfig (display_name, aliases, historical_names,
               required_params, critical_fields,
               param_map, defaults, calculator_titles)
    │
    ├── validate()           при импорте — структура
    └── validate_external()  в CI + health check — сеть

request_id (создаётся в начале intake, сквозной через все слои)
    │
    ▼
ExtractedField (source, validated, reason)
    │
    ▼
policy table: should_confirm(field, field_name, product_config)
    │
    ▼
FSM draft → SQLite (request_id + product_id + params + status)
    │
    ▼
operation_log (request_id + stage + status + external_id)
    │
    ├── Excel:   preflight → checkpoint → execution guard → resume
    ├── Sheets:  lookup(request_id) → created|updated|already_exists
    └── YouGile: SQLite mapping → created|already_exists|failed
```

---

## Что меняется после волны 2

```
СЕЙЧАС                              ПОСЛЕ ВОЛНЫ 2
──────────────────────────────────  ──────────────────────────────────
5 файлов правим вручную         →   ProductConfig — один источник
display_name как ключ везде     →   product_id стабильный ключ
retry создаёт дубли             →   idempotency через request_id
assert в валидации              →   ProductConfigError, fail-fast
LLM принимает решения           →   policy table, детерминировано
FSM знает о каждом продукте     →   FSM читает конфиг
/do-feature для продуктов       →   /add-product оркестратор (волна 3)
Документация вручную            →   hook на product-значимые файлы
QA вручную                      →   pre-deploy-qa gate
```
