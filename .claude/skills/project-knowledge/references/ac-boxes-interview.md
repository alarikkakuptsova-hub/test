# AC Boxes Interview Result

Product: `Короба кондиционеров`

Product id: `ac_boxes`

Status: interview completed and confirmed.

## Shared Rules Confirmed During Interview

These rules apply to every product, not only `ac_boxes`.

1. Shared color parsing lives in `bot/products/colors.py`.
2. Known voice/color names normalize to RAL codes:
   - `белый` -> `9003`
   - `графит` -> `7024`
   - `шоколад` -> `8017`
   - `черный` / `чёрный` -> `9005`
3. Unknown color names require RAL clarification. Do not guess.
4. The bot asks whether a drawing exists.
5. If a drawing exists, the manager can attach an image or PDF.
6. Multi-page PDFs require selecting the product-relevant page/image.
7. The selected drawing image is inserted into Excel named range `МЕСТО_ЧЕРТЕЖА`.
8. If automatic selection is unavailable or uncertain, the manager chooses from previews.
9. YouGile request data and document references belong in card Description and chat as clickable filenames, not visible raw URLs.
10. Description includes:
   - `КП: <a href="uploaded_url"><filename></a>`
   - `Чертёж: <a href="uploaded_url"><filename></a>, страница <N>`
   - or `Чертёж: не приложен`

## Identity And Aliases

1. This is an existing product, not a new product.
2. Canonical name: `Короба кондиционеров`.
3. Existing product id: `ac_boxes`.
4. Alias research handoff is required before alias changes.
5. Strong alias candidates from product-alias-researcher/Faraday:
   - `короб для кондиционера`
   - `короба для кондиционеров`
   - `короб кондиционера`
   - `короб под кондиционер`
   - `короб для наружного блока кондиционера`
   - `короб для внешнего блока кондиционера`
   - `декоративный короб для кондиционера`
   - `защитный короб для кондиционера`
   - `защитно-декоративный короб для кондиционера`
   - `фасадный короб для кондиционера`
6. Risky adjacent-category terms are not accepted without explicit confirmation:
   - `корзина для кондиционера`
   - `экран для кондиционера`
   - `решетка для кондиционера`
   - `панель для кондиционера`
   These terms should trigger the generic product-choice button flow when no stronger product alias is present; do not silently map them to `ac_boxes`.

## Intake And FSM Rules

1. Required calculation data:
   - width
   - height
   - depth / offset / distance from wall
   - quantity
   - color
   - box variant: with extension or without extension
2. If the manager names the variant in the first message, accept it and do not show variant buttons.
3. If the variant is missing, set the default variant to `С удлинителем` and
   tell the manager in the clarification/confirmation text. Do not ask the
   manager to choose the variant just because it was omitted. Because the
   default is the extension variant, still ask for facade thickness
   (`утеплитель + вент зазор`) when it was not provided.
3a. Variant buttons are used when the manager edits the variant, not as the
   default path for an omitted variant:
   - `С удлинителем`: for buildings with ventilated facades
   - `Без удлинителя`: for mounting on a wall without insulation
4. If all fields are present in the first message, parse them and do not ask extra questions.
5. Missing fields are always requested before calculation.
5a. Excel calculator file must follow the selected variant:
   - `with_extension` -> `Калькуляция короба кондиционеров +КП автомат С УДЛИНИТЕЛЕМ V2.xlsx`
   - `without_extension` -> `Калькуляция короба кондиционеров +КП автомат БЕЗ УДЛИНИТЕЛЯ V2.xlsx`
6. Ask whether all boxes are the same size.
7. Ask whether all boxes are the same color.
8. Quantity by colors must match total quantity. If not, ask for corrected distribution.
9. A КП row is one unique combination of:
   - variant
   - size
   - color
   - quantity
10. Color does not affect price. Different colors still become separate КП rows.
11. Several calculated box types are stored in bot params as `positions`.
    Each position contains `width`, `height`, `depth`, `color`, `quantity`,
    `variant`, and optional `facade_thickness`.
12. One calculation may contain at most 3 `positions`, matching Excel blocks
    `короб 1`, `короб 2`, and `короб 3`. If there are more than 3 different
    sizes, create a separate calculation; the bot must not silently ignore
    extra positions.
13. If there are more than 3 colors for the same size, calculate that size once
    in the `Короба` sheet, then add the remaining colors as extra rows in the
    КП sheet with the unit price formula linked to the calculated block. Color
    does not affect price.
13. `Изменить заявку` should let the manager choose what to edit:
   - variant
   - sizes
   - facade thickness, only for `С удлинителем`
   - cassette thickness, default metal `0,8 мм`
   - colors
   - quantity
   - city
   - client
   - delivery date
   - text/voice correction

## Excel Rules

1. Delivery city is written only to the first calculation block:
   - `Короба!B1`
2. Without extension:
   - facade thickness is always `0`
   - cassette thickness defaults to metal `0,8 мм`, but the manager can change it
   - box 1: height `C3`, depth `C4`, width `C5`, facade `C6=0`, cassette `C8`, color `C11`, quantity `C14`, unit price `C13`, total `C15`
   - box 2: height `C35`, depth `C36`, width `C37`, facade `C38=0`, cassette `C40`, color `C43`, quantity `C46`, unit price `C45`, total `C47`
   - box 3: height `C67`, depth `C68`, width `C69`, facade `C70=0`, cassette `C72`, color `C75`, quantity `C78`, unit price `C77`, total `C79`
3. With extension:
   - ask for facade thickness as `утеплитель + вент зазор`
   - assume the same thickness for all boxes by default
   - allow different thickness per box when needed
   - cassette thickness defaults to metal `0,8 мм`, but the manager can change it
   - box 1: height `C3`, depth `C4`, width `C5`, facade `C6`, cassette `C8`, color `C11`, quantity `C14`, unit price `C13`, total `C15`
   - box 2: height `C36`, depth `C37`, width `C38`, facade `C39`, cassette `C41`, color `C44`, quantity `C47`, unit price `C46`, total `C48`
   - box 3: height `C69`, depth `C70`, width `C71`, facade `C72`, cassette `C74`, color `C77`, quantity `C80`, unit price `C79`, total `C81`

## Dimension Clarification

Compact unlabeled triples such as `570*630*900` must not go straight to calculation. Store the parsed values as a draft, but ask the manager to confirm that the order is `ширина × высота × глубина` or send labeled sizes.

## External Systems

1. YouGile column stays:
   - `9cb0136b-aba1-4d4a-910c-4e9ab8ef0578`
2. YouGile card title includes the variant:
   - `{object_name} — Короба кондиционеров с удлинителем`
   - `{object_name} — Короба кондиционеров без удлинителя`
3. Google Sheets product row includes the variant.
4. КП PDF filename includes the variant.
5. All request data and document references go to YouGile Description.

## Recognition Examples

1. `Северный, короба под кондиционеры без удлинителя. Ширина девятьсот, высота шестьсот, глубина пятьсот пятьдесят. Двадцать штук, цвет графит. Клиент Ромашка, Владивосток, нужно к двадцатому мая.`
2. `По объекту Атлант нужны короба с удлинителем, фасад триста миллиметров. Ширина 1000, высота 700, вынос 600. Цвет белый, 12 штук. Клиент Строй ДВ, город Хабаровск, поставка на 15 июня.`
3. `Короба на Восточный, размер одинаковый: ширина 900, высота 600, глубина 550. Всего 20, из них 12 графит и 8 белых. Лучше с удлинителем, фасад 300. Клиент Альфа, город Владивосток.`
4. `По объекту Садовый короба кондиционеров. Два размера: первые ширина 900 высота 600 вынос 550, десять штук графит; вторые ширина 800 высота 500 глубина 450, пять штук белые. Без удлинителя. Клиент Монолит, город Уссурийск, срок конец месяца.`
5. `Короба под кондиционеры на объект Заря, двадцать штук, ширина 900 высота 600, цвет графит. Клиент Восток, Владивосток.`

## Readiness Gates

1. Dry-run on all five recognition examples.
2. `python scripts/product_orchestrator.py ac_boxes`
3. `python scripts/product_orchestrator.py --all`
4. `python scripts/llm_quality.py`
5. `python scripts/pre_deploy_qa.py`
6. Manual Telegram verification of at least:
   - without extension, one size, one color
   - with extension, one size, several colors
   - different sizes and colors with drawing PDF
