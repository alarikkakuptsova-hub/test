# Orchestrator Failure Registry

This registry is the product's memory of live and near-live failures.

Rule: a failure is not closed when it is fixed manually. It is closed only when
the orchestrator can prevent or catch it before the next live Telegram test.

## Operating Contract

1. Every new live or near-live failure gets an entry in this file.
2. Every entry must name the prevention mechanism:
   - deterministic code guard,
   - targeted regression in `scripts/orchestrator_gate.py`,
   - `scripts/pre_deploy_qa.py` check,
   - or an explicit manual blocker when automation is not yet possible.
3. Do not invite or run a live Telegram test until `python scripts/orchestrator_gate.py`
   is green. Use `python scripts/pre_deploy_qa.py` for phase/deploy readiness.
4. If a failure happened in live Telegram, the same class of failure must be
   represented here before the work is considered done.

## Known Failures

### ORCH-2026-05-18-001: AC-box aliases were incomplete

- Symptom: confirmed wording such as `фасадный короб для кондиционера` was not
  guaranteed by the registry contract.
- Prevention: confirmed aliases live in `bot/products/registry.py`; risky
  adjacent terms such as `корзина для кондиционера` are explicitly excluded.
- Gate coverage:
  - `tests/test_product_registry.py::test_ac_boxes_exposes_confirmed_aliases_without_risky_adjacent_terms`
  - `tests/test_llm_mapping.py::test_ac_boxes_confirmed_aliases_resolve_without_accepting_adjacent_terms`
  - `tests/test_intake_logic.py::test_product_choice_text_resolves_product_alias_without_risky_basket_guess`

### ORCH-2026-05-18-002: AC-box illustration disappeared from confirmation

- Symptom: the manager reached the final `Отправить` screen for `Короба
  кондиционеров`, but the expected size illustration was absent.
- Prevention: AC-box confirmation responses include
  `intake_rules.AC_BOX_ILLUSTRATION` when the image exists.
- Gate coverage:
  - `tests/test_intake_logic.py::test_ac_boxes_confirmation_sends_size_illustration`
  - `scripts/orchestrator_gate.py` includes that targeted regression.

### ORCH-2026-05-18-003: Retry button lost context after bot restart

- Symptom: after a failed external step and bot restart, pressing `Повторить
  незавершённые шаги` returned `Нет активной заявки для повтора`.
- Prevention: retry restores the latest `request_drafts.status='draft'` row for
  the manager when FSM memory no longer has `request_id` and `product_type`.
- Gate coverage:
  - `tests/test_intake_logic.py::test_retry_button_restores_latest_draft_after_restart`
  - `scripts/orchestrator_gate.py` includes that targeted regression.

### ORCH-2026-05-18-004: Google Sheets credentials path used mojibake absolute path

- Symptom: Excel created the КП, then `sheets` failed with
  `FileNotFoundError` for a mojibake `GOOGLE_SERVICE_ACCOUNT_JSON` path.
- Prevention: live `.env` must use a workspace-relative path:
  `GOOGLE_SERVICE_ACCOUNT_JSON=credentials/google-service-account.json`.
- Gate coverage:
  - `scripts/pre_deploy_qa.py` is the required phase/deploy gate before live
    verification.
  - Manual live-run preflight must verify that
    `Path(config.GOOGLE_SERVICE_ACCOUNT_JSON).exists()` is true before starting
    polling.
- Follow-up automation target: move this manual preflight into a dedicated
  executable live-readiness check before future live restarts.

### ORCH-2026-05-18-005: Host environment BOT_TOKEN overrode `.env`

- Symptom: `.env` had the current token, but the process read an older host
  `BOT_TOKEN` and Telegram returned `Unauthorized: invalid token specified`.
- Prevention: live restart commands must set `BOT_TOKEN` from `.env` in the
  same process environment that starts `python -u -m bot.main`.
- Gate coverage:
  - Manual live-run preflight must print only token length/source safety checks,
    never the token value.
- Follow-up automation target: use a single checked live-run wrapper that loads
  `.env` and refuses to start when the effective token does not match `.env`.

### ORCH-2026-05-18-006: AC-box default variant regressed to a question

- Symptom: when `тип_короба` was not provided, the bot asked the manager to
  choose a variant instead of applying the product default.
- Product rule: missing `тип_короба` defaults to `С удлинителем`; the manager
  must be told about the default in the clarification/confirmation message.
  Because this default is the extension variant, `толщина_фасада` remains
  required when it was not provided.
- Prevention: intake applies `тип_короба=with_extension` before confirmation
  and renders a manager-facing default notice with HTML emphasis.
- Gate coverage:
  - `tests/test_intake_logic.py::test_ac_boxes_missing_defaults_variant_to_extension_and_notifies_manager`
  - `tests/test_intake_logic.py::test_ac_boxes_default_variant_notice_is_sent_with_html`
  - `tests/test_product_intake_rules.py::test_ac_boxes_missing_rules_default_variant_to_extension`
  - `scripts/orchestrator_gate.py` includes the targeted intake regressions.

### ORCH-2026-05-18-007: AC-box default notice needed a direct variant switch

- Symptom: in live Telegram, the AC-box missing-params prompt said
  how to change the default `С удлинителем`, but the inline keyboard only
  showed `Оставить 0,8 мм`.
- Prevention: missing-params responses that apply the AC-box default variant
  include a direct `Без удлинителя` button. Pressing it immediately sets
  `тип_короба=without_extension` and removes `толщина_фасада` from the missing
  fields for that calculation.
- Gate coverage:
  - `tests/test_intake_logic.py::test_ac_boxes_missing_prompt_without_extension_button_accepts_variant`
  - `tests/test_intake_logic.py::test_ac_boxes_initial_missing_prompt_shows_without_extension_button`
  - `tests/test_intake_logic.py::test_ac_boxes_default_variant_notice_is_sent_with_html`
  - `scripts/orchestrator_gate.py` includes the targeted variant-switch regression.

### ORCH-2026-05-18-008: Ordered AC-box dimension answers were not accepted

- Symptom: the missing-params prompt listed AC-box dimensions as
  `Ширина`, `Высота`, `Глубина`, but a manager reply such as `570, 650, 900`
  was not accepted as those three values in the displayed order.
- Prevention: while `размеры_короба` is missing, a short numeric answer with
  at least three values fills `ширина`, `высота`, and `глубина` in prompt order
  and clears the dimension confirmation blocker.
- Gate coverage:
  - `tests/test_intake_logic.py::test_ac_boxes_ordered_dimensions_answer_fills_width_height_depth`
  - `scripts/orchestrator_gate.py` includes the targeted ordered-dimensions regression.

### ORCH-2026-05-18-009: Company name was accepted as delivery city

- Symptom: in a live balcony request, the КП line `Цена указана в г` showed
  `ООО Маринад`. The saved draft for request `85` had both
  `client_name=ООО Маринад` and `delivery_city=ООО Маринад`.
- Cause: when several fields were missing, the short-answer city heuristic
  treated a company-like answer as a city-only reply.
- Prevention: company-like answers starting with `ООО`, `ИП`, `АО`, `ПАО`,
  `ЗАО`, or `ОАО` are not accepted as delivery-city guesses. If city is still
  missing, the bot keeps asking for `Город поставки`.
- Gate coverage:
  - `tests/test_intake_logic.py::test_answer_missing_param_does_not_treat_company_as_city`
  - `tests/test_intake_logic.py::test_answer_missing_delivery_city_rejects_company_like_reply`
  - `scripts/orchestrator_gate.py` includes the grouped-reply regression.

### ORCH-2026-05-19-010: Grouped AC-box reply dropped sequential dimensions

- Symptom: in live Telegram AC-box intake, the manager replied with a grouped
  clarification:
  `Количество: 2`, `900 600 450`, `Цвет: графит`,
  `Толщина фасада: 300`. The bot accepted the labelled fields but re-asked
  for `Ширина`, `Высота`, and `Глубина`.
- Cause: fresh AC-box dimension fallback only accepted a bare three-number
  answer when the whole message was exactly the triplet. It did not inspect
  separate lines inside a grouped clarification.
- Prevention: when all three fresh dimension fields are missing, intake now
  accepts either a whole-message bare triplet or a separate bare-triplet line
  inside a grouped answer, while still ignoring unrelated labelled numbers
  such as quantity and facade thickness.
- Gate coverage:
  - `tests/test_intake_logic.py::test_ac_boxes_grouped_reply_accepts_sequential_dimension_line`
  - `tests/test_intake_logic.py::test_ac_boxes_sequential_numbers_fill_fresh_dimension_fields`

### ORCH-2026-05-19-011: Internal option values leaked into manager UI

- Symptom: flexible-border confirmation showed an internal value such as
  `l_bordure` in `Тип бордюра`, and button clicks only answered `Принято`
  or had no callback text, so the manager could not see which choice the bot
  accepted.
- Product rule: manager-facing Telegram text must use Russian labels for
  option values. Every manager button click must receive a concrete callback
  acknowledgement that names the accepted choice or action.
- Prevention: order summaries and edit menus render button-backed values
  through shared option-label formatting. Product option callbacks answer with
  `Выбрано: <поле> — <значение>`, product selection names the selected product,
  and intake no longer uses empty `callback.answer()` calls.
- Gate coverage:
  - `tests/test_intake_logic.py::test_render_order_summary_uses_russian_labels_for_button_values`
  - `tests/test_intake_logic.py::test_flexible_bordure_button_ack_names_selection_and_summary_is_russian`
  - `tests/test_intake_logic.py::test_intake_callbacks_do_not_ack_with_empty_text`
