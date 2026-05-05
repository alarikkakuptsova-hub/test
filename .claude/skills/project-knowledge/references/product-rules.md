# Product Calculation Rules

Business rules for intake, calculator selection, KPI generation, Sheets, and YouGile.

---

## Common Rules For All Products

1. A request must not proceed to calculation without:
   - object name
   - client name / company name
   - desired delivery date
   - delivery city
   - quantity
   - product-required parameters
2. Client phone is optional. It is collected when the manager wants to send the finished KPI directly to the client.
3. If several required fields are missing, the bot should ask for them in one grouped follow-up, not one by one.
4. The grouped follow-up must accept both:
   - one text reply
   - one voice reply
5. Every product goes through the same confirmation screen before calculation:
   - `Отправить`
   - `Изменить заявку`
   - `Отменить`
6. In every KPI, on the same line as `Коммерческое предложение`, the bot must append:
   - `Объект "<OBJECT_NAME>"`
7. In every KPI, add item `11` after the storage clause:
   - `Желаемая дата поставки на объект: <DD.MM.YYYY>`
8. If a drawing is attached:
   - image formats can be inserted directly
   - PDF drawings must be converted to an image before insertion into Excel
9. The same KPI PDF must:
   - be sent to the manager in Telegram
   - be attached to the YouGile card
10. If a drawing exists, it must also be attached to the YouGile card.
11. Before calculation, the bot must synchronize the local Excel calculator with YouGile:
   - prefer file date
   - if file date is unavailable, use task update date
   - if the YouGile version is newer, replace the local file

---

## Балконные ограждения

Source: `Правила рассчета для балконов.txt`

1. Means railing for glazed loggias.
2. If length is greater than `4000 mm`, this is not a balcony quote anymore:
   - route to `Незадымляемые переходы`
   - use the corresponding calculator
3. Overall height below `1200 mm` is not allowed by GOST.
4. Standard balcony height is usually `1250 mm`.
5. Default color is `RAL 9005` (black).
6. Before calculation, the manager must see the defaults and either keep or change them.
7. Required balcony intake fields:
   - object name
   - client name / company name
   - length
   - quantity
   - desired delivery date
   - delivery city
8. Phone is optional for balcony intake.
9. Balcony calculator input cells:
   - `Балконы!C4` -> length
   - `Балконы!C5` -> overall height
   - `Балконы!C10` -> color
   - `Балконы!C15` -> quantity
10. Delivery city for balconies is written to:
   - `Балконы!B1`

---

## Незадымляемые переходы

1. Selected directly by product type, or indirectly when balcony length is greater than `4000 mm`.
2. Delivery city is written to:
   - `Балконы!D1`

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
