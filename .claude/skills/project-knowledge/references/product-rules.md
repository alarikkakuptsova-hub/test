# Product Calculation Rules

Business rules for intake, calculator selection, KPI generation, Sheets, and YouGile.

---

## Common Rules For All Products

New product onboarding is owned by `product_orchestrator`. Do not add or change
new-product contracts manually before the orchestrator interview is complete and
accepted. If interview answers are incomplete, status is
`BLOCKED: interview incomplete`; stop and show blockers instead of editing
`bot/products/registry.py`, `bot/services/llm.py`, intake rules, tests, specs,
or product documentation.

Product contracts live in `bot/products/registry.py`. Update that registry first when product aliases, required params, defaults, Excel cells, YouGile columns, calculator filenames, calculator-card titles, or intake FSM behavior change.

FSM behavior belongs in `ProductConfig`:
- quantity passthrough to calculator params: `quantity_param`
- length normalization: `normalize_length_param`
- length-based product routing: `length_routing`
- manager defaults confirmation: `defaults_confirmation_fields`

1. For every supported product, the bot must collect these common business fields:
   - object name
   - client name / company name
   - desired delivery date
   - delivery city
2. A request must not proceed to calculation without:
   - all common business fields above
   - quantity
   - product-required parameters
3. Client phone is optional. It is collected when the manager wants to send the finished KPI directly to the client.
4. If several required fields are missing, the bot should ask for them in one grouped follow-up, not one by one.
5. The grouped follow-up must accept both:
   - one text reply
   - one voice reply
6. Every product goes through the same confirmation screen before calculation:
   - `Отправить`
   - `Изменить заявку`
   - `Отменить`
7. In every KPI, on the same line as `Коммерческое предложение`, the bot must append:
   - `Объект "<OBJECT_NAME>"`
8. In every KPI, add item `11` after the storage clause:
   - `Желаемая дата поставки на объект: <DD.MM.YYYY>`
9. If a drawing is attached:
   - image formats can be inserted directly
   - PDF drawings must be converted to an image before insertion into Excel
10. The same KPI PDF must:
   - be sent to the manager in Telegram
   - be attached to the YouGile card
11. If a drawing exists, it must also be attached to the YouGile card.
12. In the YouGile card `Описание` tab, generated documents must be referenced by readable clickable file names:
   - `КП: <a href="uploaded_url"><filename></a>`
   - `Чертёж: <a href="uploaded_url"><filename></a>`
   - do not show raw `yougile.com/user-data/...` URLs as visible text in the description
   - do not show raw `yougile.com/user-data/...` URLs as visible text in task chat messages either
13. Before calculation, the bot must synchronize the local Excel calculator with YouGile:
   - prefer file date
   - if file date is unavailable, use task update date
   - if the YouGile version is newer, replace the local file
14. Before Excel starts, the bot must save a SQLite draft and run Excel preflight. If preflight fails, managers can retry without re-entering all request data.
15. Critical fields (`client_name`, `delivery_date`) are confirmed when they come only from LLM. Regex/user/default validated values do not need extra confirmation.

---

## Балконные ограждения

Source: `Правила рассчета для балконов.txt`

1. Means railing for glazed loggias.
2. If length is greater than `4000 mm`, this is not a balcony quote anymore:
   - route to `Ограждения для незадымляемых переходов`
   - use the corresponding calculator
   - rename the product in user-facing flow and generated artifacts
   - warn the manager that the product was replaced because the length is greater than `4000 mm`
3. If length is `4000 mm` or less, keep the product as `Ограждения для застеклённых лоджий`.
4. Balcony height must stay within the GOST balcony range `1200-1250 mm`.
5. If the requested height is outside the balcony range, the KPI must not call it balcony railing; use perimeter railing wording instead.
6. Standard balcony height is usually `1250 mm`.
7. Default material is black metal; managers usually do not say this explicitly.
8. Default color is `RAL 9005` (black), but another color can be specified by the manager.
9. Before calculation, the manager must see the defaults and either keep or change them.
10. Required balcony intake fields:
   - object name
   - client name / company name
   - length
   - quantity
   - desired delivery date
   - delivery city
11. Phone is optional for balcony intake.
12. Balcony calculator input cells:
   - `Балконы!C4` -> length
   - `Балконы!C5` -> overall height
   - `Балконы!C10` -> color
   - `Балконы!C15` -> quantity
13. Delivery city for balconies is written to:
   - `Балконы!B1`

Historical names:
- `Балконы / ограждения`

---

## Ограждения для незадымляемых переходов

1. Selected directly by product type, or indirectly when balcony length is greater than `4000 mm`.
2. Required smoke-passage intake fields:
   - object name
   - client name / company name
   - length
   - quantity
   - desired delivery date
   - delivery city
3. Product-required calculator params:
   - `длина`
4. Default values when missing:
   - `высота_общая`: `1250`
   - `цвет`: `9005`
5. Calculator input cells:
   - `Балконы!C4` -> length
   - `Балконы!C5` -> overall height
   - `Балконы!C13` -> color
   - `Балконы!C17` -> quantity
6. Delivery city is written to:
   - `Балконы!D1`
7. YouGile operational column is the same as balcony/glazed-loggia products:
   - `86808840-3106-4634-a46b-97d3ca168940`
8. Google Sheets keeps the actual product name:
   - `Ограждения для незадымляемых переходов`

Historical names:
- `Незадымляемые переходы`

---

## Реечные потолки

1. Delivery city is written to:
   - `Потолки!C2`

---

## Реечные фасады

1. Delivery city is written to:
   - `Фасады!C2`

---

## Короба кондиционеров

1. Delivery city is written to:
   - `Короба!B1`

---

## Гибкие бордюры

Source: product onboarding interview 2026-05-18.
Interview status: closed and accepted. Do not restart the interview for this
product unless the user explicitly asks to reopen it.

1. Canonical product name:
   - `Гибкие бордюры`
2. `Гнутый профиль` is not a separate product. It belongs to the same product:
   - `Гибкие бордюры`
3. Confirmed aliases:
   - `гибкие бордюры`
   - `гибкий бордюр`
   - `гнутый профиль`
   - `гнутые профили`
   - `профиль гнутый`
   - `L-бордюр`
   - `Л-бордюр`
   - `Т-бордюр`
   - `T-бордюр`
   - `бордюр под брусчатку`
   - `гибкий бордюр под брусчатку`
4. Product variants:
   - default: `L-бордюр`
   - `T-бордюр` only when request explicitly says `Т-бордюр`, `T-бордюр`, or `под брусчатку`
5. L-variant required intake fields:
   - object name
   - client name / company name
   - quantity
   - desired delivery date
   - delivery city
   - `длина`
   - `высота`
6. T-variant required intake fields:
   - object name
   - client name / company name
   - quantity
   - desired delivery date
   - delivery city
   - `рабочая_длина_профиля`
   - `высота`
7. Supported profile thickness values before bend and effective bend thickness:
   - `1,2 мм` -> `2,4 мм`
   - `1 мм` -> `2 мм`
   - `0,75 мм` -> `1,5 мм`
   - `0,65 мм` -> `1,3 мм`
8. Default values:
   - `тип_бордюра`: `L-бордюр`
   - `толщина_профиля`: `1,2`
   - `рабочая_длина_профиля`: `1200`
   - `длина_монтажной_части`: `70`
   - `место_под_покрытие`: `70` for T-variant
   - `тип_покрытия`: `ОЦИНКОВАННЫЙ`
9. L-variant calculator:
   - `Калькулятор бордюры L-тип + КП автомат.xlsx`
   - `Бордюры!C3` -> length
   - `Бордюры!C5` -> working profile length
   - `Бордюры!C6` -> height
   - `Бордюры!C7` -> mounting part length
   - `Бордюры!C8` -> profile thickness before bend
   - `Бордюры!C10` -> coating type
10. T-variant calculator:
   - `Калькулятор Т-бордюры + КП автомат.xlsx`
   - `Бордюры!C3` -> quantity
   - `Бордюры!C4` -> working profile length
   - `Бордюры!C5` -> height
   - `Бордюры!C6` -> paving/coating space
   - `Бордюры!C7` -> mounting part length
   - `Бордюры!C8` -> profile thickness before bend
   - `Бордюры!C10` -> coating type
11. Delivery city is written to for both variants:
   - `Бордюры!B1`
12. YouGile operational column:
   - `Малые архитектурные формы (МАФ и им сопутствующие)`
   - id: `0058a689-d7aa-4b3a-8363-9596490dfac6`
13. YouGile calculator card:
   - one card: `Гибкие бордюры +КП автомат`
   - the card contains both L- and T-variant calculators
14. First missing-parameter prompt should attach:
   - `calculators/Bordure.jpg`
15. Do not repeat the image in later clarification messages for the same request.
16. While clarification buttons are visible, all button choices remain clickable. If the manager picks one required button option, they must still be able to pick the other option in the same flow.
