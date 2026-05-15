---
created: 2026-05-15
status: draft
type: feature
size: M
---

# User Spec: intake-flow-rehearsal

## Что делаем

Создаём отдельного QA-ассистента `intake-flow-rehearsal`, который перед деплоем репетирует ключевые intake-сценарии и проверяет, что оркестратор корректно проходит runtime acceptance.

Это не часть runtime-оркестратора и не LLM-агент. Это самостоятельный deterministic assistant: skill-контракт + Python-исполнитель + общий test harness.

## Зачем

Сейчас после изменений по оркестратору остаются 5 ручных live-проверок. Они тормозят работу и создают риск: код может проходить unit-тесты, но ломать полный intake-flow, cancel, retry или artifact acceptance.

Новый ассистент переводит эти проверки в автоматический pre-deploy gate. Ручные live-проверки остаются только как редкий release-smoke для реальных внешних интеграций.

## Роль ассистента

`intake-flow-rehearsal` отвечает за проверку оркестратора, а не за выполнение реальных заказов.

Разделение ответственности:

| Компонент | Ответственность |
|-----------|-----------------|
| Оркестратор | Принимает реальные intake-заявки и проверяет артефакты заказа |
| artifact-acceptance-qa | Общий контракт качества артефактов |
| intake-flow-rehearsal | Отдельный QA-ассистент, который перед деплоем репетирует intake-flow |
| scripts/intake_flow_rehearsal.py | Детерминированный исполнитель сценариев ассистента |

## Как должно работать

Ассистент запускается из `scripts/pre_deploy_qa.py` отдельным gate после `orchestrator_gate` и до `llm_quality`:

```text
docs_freshness
skill_contracts
orchestrator_gate
intake_flow_rehearsal
llm_quality
pytest
```

Он поднимает настоящий Dispatcher in-process, подаёт синтетические Telegram Update-объекты, использует in-memory SQLite и прогоняет 5 сценариев без реального Telegram polling.

## Сценарии

1. `dry_run_no_drawing`
   - dry-run проходит без чертежа;
   - нет committed side effects в Sheets/YouGile;
   - request остаётся в dry-run состоянии.

2. `flow_no_drawing`
   - полный intake без чертежа завершается успешно;
   - `continue_after_params()` возвращает completed + accepted acceptance result;
   - PDF существует и рендерится через PyMuPDF;
   - drawing sidecar отсутствует или пустой.

3. `flow_with_drawing`
   - полный intake с PNG-чертежом завершается успешно;
   - ассистент сам строит минимальный PDF с embedded drawing через PyMuPDF;
   - visual smoke-check видит drawing в PDF;
   - YouGile получает КП и drawing attachment.

4. `cancel_during_processing`
   - отмена во время обработки приводит к `cancelled_manual`;
   - request в SQLite имеет status `cancelled_manual`;
   - после cancel нет completed downstream operations;
   - не создаются YouGile card/PDF/drawing side effects.

5. `retry_after_acceptance_gap`
   - первый прогон намеренно ломает artifact acceptance;
   - результат первого прогона фиксируется как acceptance failure;
   - retry восстанавливает недостающий артефакт;
   - второй прогон завершается completed + accepted;
   - Sheets/YouGile не дублируются.

## Что мокаем

- Telegram transport: fake session / captured Telegram HTTP methods.
- Sheets: fake service + service recorder.
- YouGile: fake service + service recorder.
- Ollama: fake extraction/response layer.
- Excel COM / xlwings: fake export, который создаёт ожидаемые artifacts.

## Что оставляем настоящим

- aiogram Dispatcher и handlers.
- `create_dispatcher()` как публичный способ собрать Dispatcher без polling.
- SQLite in-memory DB.
- Runtime acceptance logic.
- PyMuPDF render.
- Минимальный валидный PDF.
- Маленький drawing PNG fixture.

Если PyMuPDF не установлен, это blocker и красный результат rehearsal, не skip.

## Ограничения

Ассистент не покрывает:

- реальный Telegram API;
- Telegram rate limits и network failures;
- реальный Excel COM/recalc/layout;
- реальные Sheets/YouGile API;
- реальный Ollama latency и нестабильные ответы;
- качество LLM extraction, потому что это зона `llm_quality`.

Эти проверки остаются для редкого live smoke перед релизом или после изменения внешних интеграций.

## Критерии приёмки

- [ ] Создан skill-контракт `.claude/skills/intake-flow-rehearsal/SKILL.md`.
- [ ] Создан отдельный исполнитель `scripts/intake_flow_rehearsal.py`.
- [ ] Исполнитель прогоняет все 5 сценариев и печатает таблицу PASS/FAIL.
- [ ] Исполнитель возвращает non-zero exit code, если хотя бы один сценарий упал.
- [ ] Gate подключён в `scripts/pre_deploy_qa.py` между `orchestrator_gate` и `llm_quality`.
- [ ] `tests/test_quality_gates.py` защищает порядок gate'ов.
- [ ] Общие фейки вынесены в `tests/_intake_harness/`.
- [ ] Rehearsal не зависит от русских текстов сообщений и UX copy.
- [ ] Основные assertions строятся на структурных сигналах: return values, SQLite request status, operation_log, service recorder.
- [ ] Весь rehearsal укладывается примерно в 30 секунд.

## Риски

- **Риск:** rehearsal станет хрупким из-за привязки к текстам Telegram-сообщений. **Митигация:** проверять структурные сигналы, а не копирайтинг.
- **Риск:** test harness разойдётся с pytest-фейками. **Митигация:** вынести общие фейки в `tests/_intake_harness/` и использовать их и в rehearsal, и в тестах.
- **Риск:** появится соблазн добавить test-only hooks в production-код. **Митигация:** не менять runtime ради rehearsal без отдельного решения; сначала использовать существующие точки инжекта и сервисные фейки.
- **Риск:** автоматический rehearsal начнут считать полной заменой live smoke. **Митигация:** явно зафиксировать, что внешние интеграции он не покрывает.

## Как проверить

Агент проверяет:

```powershell
python scripts/intake_flow_rehearsal.py
python -m pytest tests/test_quality_gates.py
python -m pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py
python scripts/pre_deploy_qa.py
```

Пользователь вручную проверяет только итоговый смысл: что 5 прежних ручных сценариев теперь отражены в отчёте `intake_flow_rehearsal`.
