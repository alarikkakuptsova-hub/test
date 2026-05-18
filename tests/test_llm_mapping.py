import asyncio

import pytest

from bot.products.fixtures import build_product_intake_fixtures
from bot.services import llm


def test_all_products_in_param_map():
    assert set(llm.PARAM_MAP) == {
        llm.PRODUCT_REECHED_FACADES,
        llm.PRODUCT_REECHED_CEILINGS,
        llm.PRODUCT_BALCONIES,
        llm.PRODUCT_AC_BOXES,
        llm.PRODUCT_SMOKE_PASSAGES,
        llm.PRODUCT_FLEXIBLE_BORDERS,
    }
    assert not hasattr(llm, "PRODUCT_BENT_PROFILE")


def test_param_map_structure():
    for product_params in llm.PARAM_MAP.values():
        for cell_ref in product_params.values():
            assert isinstance(cell_ref, tuple)
            assert len(cell_ref) == 2
            assert all(isinstance(item, str) for item in cell_ref)


def test_build_prompt_enforces_russian_param_keys_and_quantity_rule():
    prompt = llm._build_prompt("test text", None)

    assert "все ключи внутри params должны быть ТОЛЬКО на русском языке" in prompt
    assert "Нельзя использовать английские ключи вроде length, width, height, material, quantity." in prompt
    assert "Если в тексте заявки встречается точное название продукта из каталога" in prompt
    assert "quantity не является размером в мм, см или м" in prompt
    assert "client_phone = телефон клиента как строка" in prompt
    assert "delivery_city = город поставки" in prompt
    assert f'"product_type":"{llm.PRODUCT_BALCONIES}"' in prompt


def test_build_catalog_hint_lists_products_with_param_names():
    catalog = llm._build_catalog_hint()

    assert f"- {llm.PRODUCT_BALCONIES} (params: длина)" in catalog
    assert f"- {llm.PRODUCT_AC_BOXES} (params: ширина, высота, глубина, цвет, тип_короба)" in catalog


def test_build_prompt_tells_llm_to_fill_only_missing_when_product_known():
    prompt = llm._build_prompt(
        "Тип продукта: Балконы / ограждения. Длина: 2000. Количество: 5.",
        llm.PRODUCT_BALCONIES,
    )

    assert "Детерминированный парсер уже нашёл эти значения" in prompt
    assert '"product_type": "Ограждения для застеклённых лоджий"' in prompt
    assert '"длина": "2000"' in prompt
    assert "Заполняй через LLM только отсутствующие поля" in prompt
    assert "client_name" in prompt


def test_parse_response_normalizes_alias_keys_and_fills_fields_from_text():
    raw = '{"product_type": null, "params": {"length": "2000", "height": "1200", "material": "черный металл"}, "missing": []}'
    text = (
        "Тип продукта: Балконы / ограждения. "
        "Объект: ЖК Тест. "
        "Клиент: ООО Тест. "
        "Телефон: 79991234567. "
        "Количество: 5. "
        "Дата поставки: 20.05.2026. "
        "Город поставки: Хабаровск."
    )

    result = llm._parse_response(raw, text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"]["длина"] == "2000"
    assert result["params"]["высота"] == "1200"
    assert result["params"]["материал"] == "черный металл"
    assert result["client_name"] == "ООО Тест"
    assert result["client_phone"] == "79991234567"
    assert result["object_name"] == "ЖК Тест"
    assert result["quantity"] == 5
    assert result["delivery_date"] == "20.05.2026"
    assert result["delivery_city"] == "Хабаровск"
    assert result["missing"] == []


def test_extract_phone_prefers_labeled_phone_over_numeric_markers():
    text = "Клиент: TEST_20260505-122350. Телефон: +79991234567. Количество: 5."

    assert llm._extract_phone(text) == "+79991234567"


def test_extract_client_name_normalizes_lowercase_company_prefix():
    assert llm._extract_client_name("Клиент: ооо Хамада") == "ООО Хамада"


def test_extract_phone_does_not_cross_line_boundaries():
    text = "+7 999 123-45-67\n1000х700х600"

    assert llm._extract_phone(text) == "+79991234567"


def test_extract_quantity_accepts_product_units():
    assert llm._extract_quantity("Нужно 10 изделий, длина 4500") == 10


def test_extract_delivery_date_from_labeled_text():
    text = "Желаемая дата поставки: 20.05.2026"

    assert llm._extract_delivery_date(text) == "20.05.2026"


def test_extract_delivery_date_from_bare_date():
    assert llm._extract_delivery_date("20.05.2026") == "20.05.2026"


def test_extract_delivery_city_from_labeled_text():
    text = "Город поставки: Хабаровск"

    assert llm._extract_delivery_city(text) == "Хабаровск"


def test_extract_delivery_city_without_colon():
    assert llm._extract_delivery_city("Город Иркутск") == "Иркутск"
    assert llm._extract_delivery_city("Город поставки Иркутск") == "Иркутск"


def test_extract_delivery_city_after_comma():
    text = "длина 1800, высота 1030, дата поставки 10.06.2026, город Москва."
    assert llm._extract_delivery_city(text) == "Москва"


def test_extract_delivery_city_from_delivery_context():
    assert llm._extract_delivery_city("Доставка Хабаровск") == "Хабаровск"
    assert llm._extract_delivery_city("Поставка на объект во Владивосток 20.05.2026") == "Владивосток"
    assert llm._extract_delivery_city("Отгрузка до Артема") == "Артём"
    assert llm._extract_delivery_city("Доставка Сергиев посад") == "Сергиев Посад"


def test_extract_delivery_city_finds_city_in_full_text():
    # Если в тексте упомянут известный город — он считается городом поставки
    assert llm._extract_delivery_city("Балконы. ЖК Владивосток. ООО Фасад. 2 шт. 20.05.2026.") == "Владивосток"
    # Но если города нет совсем — возвращает None
    assert llm._extract_delivery_city("Балконы. ЖК Солнечный. ООО Фасад. 2 шт. 20.05.2026.") is None


def test_deterministic_extract_returns_extracted_fields_with_sources():
    fields = llm.deterministic_extract(
        "Тип продукта: Балконы / ограждения. Клиент: ООО Тест. "
        "Дата поставки: 20.05.2026. Город поставки: Хабаровск. Длина: 2000."
    )

    assert fields["product_type"] == llm.ExtractedField(
        value=llm.PRODUCT_BALCONIES,
        source="regex",
        validated=True,
    )
    assert fields["client_name"].source == "regex"
    assert fields["client_name"].validated is True
    assert fields["params.длина"].value == "2000"
    assert fields["delivery_city"].value == "Хабаровск"


def test_deterministic_extract_marks_missing_and_invalid_fields():
    fields = llm.deterministic_extract("Дата поставки: 32.13.2026")

    assert fields["client_name"] == llm.ExtractedField(
        value=None,
        source="regex",
        validated=False,
        reason="missing",
    )
    assert fields["delivery_date"].value == "32.13.2026"
    assert fields["delivery_date"].validated is False
    assert fields["delivery_date"].reason == "invalid_format"


def test_pre_extract_from_text_returns_complete_structured_request():
    text = (
        "Тип продукта: Балконы / ограждения. "
        "Объект: ЖК Тест Task18. "
        "Клиент: ООО Тест Т18. "
        "Телефон: 79991234567. "
        "Количество: 5. "
        "Дата поставки: 20.05.2026. "
        "Город поставки: Хабаровск. "
        "Длина: 2000. "
        "Высота: 1200. "
        "Материал: черный металл."
    )

    result = llm._pre_extract_from_text(text)

    assert result == {
        "product_type": llm.PRODUCT_BALCONIES,
        "params": {
            "длина": "2000",
            "высота_общая": "1200",
        },
        "missing": [],
        "client_name": "ООО Тест Т18",
        "client_phone": "79991234567",
        "object_name": "ЖК Тест Task18",
        "quantity": 5,
        "delivery_date": "20.05.2026",
        "delivery_city": "Хабаровск",
    }


@pytest.mark.parametrize(
    "fixture",
    build_product_intake_fixtures(),
    ids=lambda fixture: fixture.product.product_id,
)
def test_generated_product_fixture_pre_extracts_required_params(fixture):
    result = llm._pre_extract_from_text(fixture.text)

    assert result["product_type"] == fixture.product.display_name
    assert result["client_name"] == "ООО Автотест"
    assert result["object_name"] == "ЖК Автотест"
    assert result["quantity"] == 3
    assert result["delivery_date"] == "20.05.2026"
    assert result["delivery_city"] == "Хабаровск"
    for param_name, expected_value in fixture.expected_params.items():
        assert result["params"][param_name] == expected_value


def test_ac_boxes_voice_style_pre_extracts_dimensions_color_and_variant():
    text = (
        "Северный, короба под кондиционеры без удлинителя. "
        "Ширина девятьсот, высота шестьсот, глубина пятьсот пятьдесят. "
        "Двадцать штук, цвет графит. Клиент Ромашка, Владивосток, нужно к двадцатому мая."
    )

    result = llm._pre_extract_from_text(text)

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert result["quantity"] == 20
    assert result["params"]["ширина"] == "900"
    assert result["params"]["высота"] == "600"
    assert result["params"]["глубина"] == "550"
    assert result["params"]["цвет"] == "7024"
    assert result["params"]["тип_короба"] == "without_extension"


def test_ac_boxes_with_extension_pre_extracts_facade_and_white_color():
    text = (
        "По объекту Атлант нужны короба с удлинителем, фасад триста миллиметров. "
        "Ширина 1000, высота 700, вынос 600. Цвет белый, 12 штук. "
        "Клиент Строй ДВ, город Хабаровск, поставка на 15 июня."
    )

    result = llm._pre_extract_from_text(text)

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert result["quantity"] == 12
    assert result["params"]["ширина"] == "1000"
    assert result["params"]["высота"] == "700"
    assert result["params"]["глубина"] == "600"
    assert result["params"]["цвет"] == "9003"
    assert result["params"]["толщина_фасада"] == "300"
    assert result["params"]["тип_короба"] == "with_extension"


def test_ac_boxes_confirmed_aliases_resolve_without_accepting_adjacent_terms():
    result = llm._pre_extract_from_text(
        "Нужен фасадный короб для кондиционера. Ширина 900, высота 600, глубина 550."
    )

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert llm._pre_extract_from_text("Нужна корзина для кондиционера")["product_type"] is None
    assert llm._pre_extract_from_text("Нужен экран для кондиционера")["product_type"] is None


def test_bordure_product_aliases_resolve_to_flexible_borders():
    flexible = llm._pre_extract_from_text("Гибкий бордюр. Длина 2000, высота 120.")
    bent = llm._pre_extract_from_text("Профиль гнутый. Длина 1200, высота 90.")
    paving = llm._pre_extract_from_text("Бордюр под брусчатку. Высота 90, рабочая длина профиля 1200.")

    assert flexible["product_type"] == llm.PRODUCT_FLEXIBLE_BORDERS
    assert flexible["params"]["длина"] == "2000"
    assert flexible["params"]["высота"] == "120"
    assert bent["product_type"] == llm.PRODUCT_FLEXIBLE_BORDERS
    assert bent["params"]["длина"] == "1200"
    assert bent["params"]["высота"] == "90"
    assert paving["product_type"] == llm.PRODUCT_FLEXIBLE_BORDERS
    assert paving["params"]["тип_бордюра"] == "t_bordure"


@pytest.mark.parametrize("trigger", ["Т-бордюр", "T-бордюр", "под брусчатку"])
def test_flexible_bordure_t_trigger_phrases_set_t_bordure_variant(trigger):
    result = llm._pre_extract_from_text(
        f"Гибкий бордюр {trigger}. Длина 2000, высота 120, толщина профиля 1,2."
    )

    assert result["product_type"] == llm.PRODUCT_FLEXIBLE_BORDERS
    assert result["params"]["тип_бордюра"] == "t_bordure"


def test_ac_boxes_pre_extracts_three_positions():
    text = (
        "Короба кондиционеров без удлинителя. Объект ЖК Трио. Клиент ООО Монтаж. "
        "Город Хабаровск, поставка 20.05.2026. "
        "Короб 1 ширина 900 высота 600 глубина 550 цвет графит 10 шт. "
        "Короб 2 ширина 1000 высота 700 глубина 600 цвет белый 5 шт. "
        "Короб 3 ширина 800 высота 500 глубина 500 цвет шоколад 2 шт."
    )

    result = llm._pre_extract_from_text(text)

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert result["missing"] == ["толщина_кассеты"]
    assert result["params"]["positions"] == [
        {
            "width": "900",
            "height": "600",
            "depth": "550",
            "color": "7024",
            "quantity": "10",
            "variant": "without_extension",
        },
        {
            "width": "1000",
            "height": "700",
            "depth": "600",
            "color": "9003",
            "quantity": "5",
            "variant": "without_extension",
        },
        {
            "width": "800",
            "height": "500",
            "depth": "500",
            "color": "8017",
            "quantity": "2",
            "variant": "without_extension",
        },
    ]


@pytest.mark.asyncio
async def test_extract_params_skips_ollama_for_complete_structured_request(monkeypatch):
    text = (
        "Тип продукта: Балконы / ограждения. "
        "Объект: ЖК Тест Task18. "
        "Клиент: ООО Тест Т18. "
        "Телефон: 79991234567. "
        "Количество: 5. "
        "Дата поставки: 20.05.2026. "
        "Город поставки: Хабаровск. "
        "Длина: 2000. "
        "Высота: 1200. "
        "Материал: черный металл."
    )

    monkeypatch.setattr(llm, "_call_ollama", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Ollama should not be called")))

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["client_name"] == "ООО Тест Т18"
    assert result["object_name"] == "ЖК Тест Task18"
    assert result["quantity"] == 5
    assert result["delivery_date"] == "20.05.2026"
    assert result["delivery_city"] == "Хабаровск"
    assert result["missing"] == []


@pytest.mark.asyncio
async def test_extract_params_skips_ollama_for_incomplete_structured_request(monkeypatch):
    text = (
        "Тип продукта: Балконы / ограждения. "
        "Количество: 5. "
        "Длина: 2000."
    )

    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Ollama should not be called")),
    )

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"] == {"длина": "2000"}
    assert result["quantity"] == 5
    assert result["missing"] == ["client_name", "object_name", "delivery_date", "delivery_city"]


@pytest.mark.asyncio
async def test_extract_params_skips_ollama_for_freeform_multiline_ac_box(monkeypatch):
    text = "\n".join(
        [
            "Короба кондиционеров",
            "ЖК Восток",
            "ООО Монтаж",
            "+7 999 123-45-67",
            "1000х700х600",
            "цвет графит",
            "2 шт",
            "без удлинителя",
            "20.05.2026",
            "г. Владивосток",
        ]
    )

    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Ollama should not be called")),
    )

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert result["params"] == {
        "ширина": "1000",
        "высота": "700",
        "глубина": "600",
        "_dimensions_order_unconfirmed": "1000×700×600",
        "цвет": "7024",
        "тип_короба": "without_extension",
    }
    assert result["client_name"] == "ООО Монтаж"
    assert result["client_phone"] == "+79991234567"
    assert result["object_name"] == "ЖК Восток"
    assert result["quantity"] == 2
    assert result["delivery_date"] == "20.05.2026"
    assert result["delivery_city"] == "Владивосток"
    assert result["missing"] == ["размеры_короба", "толщина_кассеты"]


@pytest.mark.asyncio
async def test_extract_params_skips_ollama_and_asks_missing_for_freeform_multiline_balcony(monkeypatch):
    text = "\n".join(
        [
            "Ограждения для застекленных лоджий",
            "ЖК Северный",
            "ООО Фасад",
            "+7 999 123-45-67",
            "38 шт",
            "3800 мм",
            "20.05.2026",
        ]
    )

    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Ollama should not be called")),
    )

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"] == {"длина": "3800мм"}
    assert result["client_name"] == "ООО Фасад"
    assert result["object_name"] == "ЖК Северный"
    assert result["quantity"] == 38
    assert result["delivery_date"] == "20.05.2026"
    assert result["missing"] == ["delivery_city"]


def test_normalize_length_to_mm_accepts_voice_units():
    assert llm.normalize_length_to_mm("2м") == 2000
    assert llm.normalize_length_to_mm("2,5 м") == 2500
    assert llm.normalize_length_to_mm("4500 мм") == 4500
    assert llm.normalize_length_to_mm("350 см") == 3500


def test_balcony_short_aliases_route_to_balcony_product():
    result = llm._pre_extract_from_text("Балкон. Длина: 3000.")

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"] == {"длина": "3000"}


def test_specific_product_alias_wins_over_generic_alias():
    result = llm._pre_extract_from_text("Ограждения для незадымляемых переходов. Длина: 2000.")

    assert result["product_type"] == llm.PRODUCT_SMOKE_PASSAGES


def test_balcony_missing_ignores_non_required_llm_fields():
    result = llm._merge_missing_fields(
        {
            "product_type": llm.PRODUCT_BALCONIES,
            "params": {"длина": "3800"},
            "missing": ["высота", "материал"],
            "client_name": "Ерофей",
            "object_name": "ЖК Фасад",
            "quantity": 38,
            "delivery_date": "20.05.2026",
            "delivery_city": "Ярославль",
        }
    )

    assert result == []


def test_balcony_short_alias_over_threshold_can_be_routed_to_smoke_passages():
    result = llm._pre_extract_from_text("Балконы. Длина: 4,5 м.")
    length_mm = llm.normalize_length_to_mm(result["params"]["длина"])

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert length_mm == 4500
    assert llm.resolve_balcony_product_by_length(length_mm) == llm.PRODUCT_SMOKE_PASSAGES


def test_balcony_request_extracts_explicit_height_and_color_defaults_override():
    result = llm._pre_extract_from_text(
        "Посчитай балконные ограждения. Длина: 242 м. Высота: 1030 мм. Цвет: 9006."
    )

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"]["длина"] == "242 м"
    assert result["params"]["высота_общая"] == "1030"
    assert result["params"]["цвет"] == "9006"


def test_smoke_passage_request_extracts_explicit_height_and_color_defaults_override():
    result = llm._pre_extract_from_text(
        "Ограждения для незадымляемых переходов. Длина: 242000. Высота ограждения: 1030 мм. Цвет: RAL 9006."
    )

    assert result["product_type"] == llm.PRODUCT_SMOKE_PASSAGES
    assert result["params"]["длина"] == "242000"
    assert result["params"]["высота_общая"] == "1030"
    assert result["params"]["цвет"] == "9006"


@pytest.mark.asyncio
async def test_extract_params_mock(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: '{"product_type":"Балконы / ограждения","params":{"длина":"2000"},"missing":[],"client_name":"Иван","client_phone":"+79990000000"}',
    )

    result = await llm.extract_params("test text")

    assert isinstance(result.get("extracted_fields"), dict)
    payload = {k: v for k, v in result.items() if k != "extracted_fields"}
    assert payload == {
        "product_type": llm.PRODUCT_BALCONIES,
        "params": {"длина": "2000"},
        "missing": ["object_name", "quantity", "delivery_date", "delivery_city"],
        "client_name": "Иван",
        "client_phone": "+79990000000",
        "object_name": None,
        "quantity": None,
        "delivery_date": None,
        "delivery_city": None,
    }


@pytest.mark.asyncio
async def test_extract_params_falls_back_to_pre_result_when_ollama_times_out(monkeypatch):
    text = "Балконы. ЖК Северный. ООО Фасад. 2 шт. 20.05.2026. г. Владивосток."

    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(asyncio.TimeoutError),
    )

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["params"] == {}
    assert result["client_name"] == "ООО Фасад"
    assert result["object_name"] == "ЖК Северный"
    assert result["quantity"] == 2
    assert result["delivery_date"] == "20.05.2026"
    assert result["delivery_city"] == "Владивосток"
    assert result["missing"] == ["длина"]
    assert isinstance(result.get("extracted_fields"), dict)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Балконы. жк Валентинка. ООО Фасад. 2 шт. 20.05.2026. г. Владивосток.", "ЖК Валентинка"),
        (
            "Балконы. жилой комплекс Валентинка. ООО Фасад. 2 шт. 20.05.2026. г. Владивосток.",
            "Жилой комплекс Валентинка",
        ),
        ("Балконы. дом Валентинка. ООО Фасад. 2 шт. 20.05.2026. г. Владивосток.", "Дом Валентинка"),
    ],
)
@pytest.mark.asyncio
async def test_extract_params_understands_common_object_words_for_all_products(monkeypatch, text, expected):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(asyncio.TimeoutError),
    )

    result = await llm.extract_params(text)

    assert result["product_type"] == llm.PRODUCT_BALCONIES
    assert result["object_name"] == expected


@pytest.mark.asyncio
async def test_extract_params_accepts_standalone_known_delivery_city(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(asyncio.TimeoutError),
    )

    result = await llm.extract_params("Балконы\nжк Валентинка\nООО Фасад\n2 шт\n20.05.2026\nАртем")

    assert result["object_name"] == "ЖК Валентинка"
    assert result["delivery_city"] == "Артём"


@pytest.mark.asyncio
async def test_extract_params_accepts_delivery_context_city_without_ollama(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(asyncio.TimeoutError),
    )

    result = await llm.extract_params(
        "Балконы. ЖК Валентинка. ООО Фасад. 2 шт. Длина 2000. 20.05.2026. Доставка Хабаровск"
    )

    assert result["object_name"] == "ЖК Валентинка"
    assert result["delivery_city"] == "Хабаровск"
    assert "delivery_city" not in result["missing"]


@pytest.mark.asyncio
async def test_extract_params_accepts_live_sergiev_posad_reply(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(asyncio.TimeoutError),
    )

    result = await llm.extract_params("Сергиев посад", llm.PRODUCT_AC_BOXES)

    assert result["delivery_city"] == "Сергиев Посад"
    assert "delivery_city" not in result["missing"]


@pytest.mark.asyncio
async def test_extract_params_uses_selected_product_for_forwarded_basket_followup_without_ollama(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (_ for _ in ()).throw(AssertionError("Ollama should not be called")),
    )

    result = await llm.extract_params(
        "Кол во корзины 240шт на один дом\n570*630*900",
        product_type=llm.PRODUCT_AC_BOXES,
    )

    assert result["product_type"] == llm.PRODUCT_AC_BOXES
    assert result["quantity"] == 240
    assert result["params"]["ширина"] == "570"
    assert result["params"]["высота"] == "630"
    assert result["params"]["глубина"] == "900"
    assert "цвет" in result["missing"]
    assert "тип_короба" in result["missing"]
    assert "размеры_короба" in result["missing"]
    assert "толщина_кассеты" in result["missing"]


@pytest.mark.asyncio
async def test_extract_params_marks_llm_invalid_delivery_date(monkeypatch):
    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: (
            '{"product_type":"Балконы / ограждения","params":{"длина":"2000"},'
            '"missing":[],"client_name":"Иван","object_name":"ЖК Тест",'
            '"quantity":3,"delivery_date":"32.13.2026","delivery_city":"Хабаровск"}'
        ),
    )

    result = await llm.extract_params("test text")

    field = result["extracted_fields"]["delivery_date"]
    assert result["delivery_date"] == "32.13.2026"
    assert field.source == "llm"
    assert field.validated is False
    assert field.reason == "invalid_format"


@pytest.mark.asyncio
async def test_extract_params_invalid_json(monkeypatch):
    monkeypatch.setattr(llm, "_call_ollama", lambda text, product_type=None: "not json")

    result = await llm.extract_params("test text")

    assert isinstance(result.get("extracted_fields"), dict)
    payload = {k: v for k, v in result.items() if k != "extracted_fields"}
    assert payload == {
        "product_type": None,
        "params": {},
        "missing": ["client_name", "object_name", "quantity", "delivery_date", "delivery_city"],
        "client_name": None,
        "client_phone": None,
        "object_name": None,
        "quantity": None,
        "delivery_date": None,
        "delivery_city": None,
    }
