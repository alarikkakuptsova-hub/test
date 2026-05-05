# Product Calculation Rules

Business rules for each product type. Read this file when working on intake, LLM extraction, calculator filling, and KP generation.

---

## Common Rules For All Products

1. The bot must not allow a request to go to calculation without:
   - object name
   - client name / company name
   - desired delivery date
2. Client contact details are optional. They are collected when the manager wants to send the finished KP directly to the client.
3. In every KP, on the same line where `Коммерческое предложение` is written, the bot must append:
   - `Объект "<OBJECT_NAME>"`
4. In every KP, add item `11` after the storage clause:
   - `Желаемая дата поставки на объект: <DD.MM.YYYY>`
5. These rules apply to all supported products, not only balconies.

---

## Балконные ограждения

Source: `Правила рассчета для балконов.txt`

1. `Балконное ограждение` means railing for glazed loggias.
2. If length is greater than `4000 mm`, this is not a balcony railing quote; it should be treated as `Незадымляемые переходы` and routed to another calculator.
3. Overall height below `1200 mm` is not allowed by GOST.
4. Standard balcony height is usually `1250 mm`.
5. Default color is `RAL 9005` (black).
6. If the customer needs a non-default height or color, the manager must explicitly confirm or change these defaults before calculation.
7. For balcony intake, the bot must know:
   - object name
   - client name / company name
   - length of the glazed-loggia railing
   - quantity
   - desired delivery date to site
8. Phone is optional for balcony intake as well.
9. The balcony calculator input cells are:
   - `Балконы!C4` -> length
   - `Балконы!C5` -> overall height
   - `Балконы!C10` -> color
   - `Балконы!C15` -> quantity
10. The KP must display:
   - object name in the `Коммерческое предложение` title line
   - desired delivery date as item `11` after the storage block

---

## Незадымляемые переходы

Rules to be expanded.

---

## Реечные потолки

Rules to be expanded.

---

## Реечные фасады

Rules to be expanded.

---

## Короба кондиционеров

Rules to be expanded.
