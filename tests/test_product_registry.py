import pytest

from bot.products import registry
from bot.services import llm


def test_registry_exports_all_product_maps_with_same_keys():
    expected = {product.display_name for product in registry.PRODUCTS}

    assert set(registry.PARAM_MAP) == expected
    assert set(registry.REQUIRED_PARAMS) == expected
    assert set(registry.PRODUCT_ALIASES) == expected
    assert set(registry.CALCULATOR_FILES) == expected
    assert set(registry.DELIVERY_CITY_CELLS) == expected
    assert set(registry.COLUMN_MAP) == expected
    assert set(registry.CALCULATOR_CARD_TITLES) == expected


def test_registry_required_params_have_excel_mapping():
    for product in registry.PRODUCTS:
        for param_name in product.required_params:
            assert param_name in product.param_map


def test_llm_fixtures_cover_each_required_param():
    examples = {
        "длина": "Длина: 2000.",
        "высота": "Высота: 1200.",
        "ширина": "Ширина: 800.",
        "глубина": "Глубина: 600.",
        "материал": "Материал: черный металл.",
        "цвет": "Цвет: 9005.",
    }

    for product in registry.PRODUCTS:
        text = f"Тип продукта: {product.display_name}. " + " ".join(
            examples[param_name] for param_name in product.required_params
        )
        fields = llm.deterministic_extract(text, product.display_name)

        for param_name in product.required_params:
            field = fields[f"params.{param_name}"]
            assert field.validated is True
            assert field.value is not None


def test_registry_full_product_config_contract():
    for product in registry.PRODUCTS:
        assert product.version >= 1
        assert product.product_id.isascii()
        assert product.critical_fields == frozenset({"delivery_date", "client_name"})
        assert not (set(product.defaults) & set(product.required_params))
        if product.quantity_param is not None:
            assert product.quantity_param in product.param_map
        if product.normalize_length_param is not None:
            assert product.normalize_length_param in product.param_map
        for field_name in product.defaults_confirmation_fields:
            assert field_name in product.defaults
        if product.length_routing is not None:
            assert product.length_routing.param_name in product.param_map
            assert registry.get_product(product.length_routing.target_product_id)

    assert registry.HISTORICAL_PRODUCT_NAMES["Балконы / ограждения"] == registry.PRODUCT_BALCONIES
    assert registry.HISTORICAL_PRODUCT_NAMES["Незадымляемые переходы"] == registry.PRODUCT_SMOKE_PASSAGES
    assert registry.get_default_product().product_id == registry.DEFAULT_PRODUCT_ID


def test_registry_rejects_duplicate_alias_between_products():
    first = registry.PRODUCTS[0]
    second = registry.PRODUCTS[1]
    duplicate = registry.ProductConfig(
        product_id="duplicate_alias_product",
        display_name="Тестовый продукт",
        version=1,
        aliases=(first.aliases[0],),
        historical_names=(),
        required_params=("длина",),
        param_map={"длина": ("КП", "A1")},
        delivery_city_cell=("КП", "A2"),
        yougile_column="column",
        calculator_file="calculator.xlsx",
        calculator_titles=("Calculator",),
    )

    with pytest.raises(registry.ProductConfigError, match="belongs to both"):
        registry.validate_registry((first, second, duplicate))


def test_registry_rejects_defaults_that_conflict_with_required_params():
    with pytest.raises(registry.ProductConfigError, match="defaults conflict"):
        registry.ProductConfig(
            product_id="bad_defaults_product",
            display_name="Плохой продукт",
            version=1,
            aliases=("плохой продукт",),
            historical_names=(),
            required_params=("длина",),
            param_map={"длина": ("КП", "A1")},
            delivery_city_cell=("КП", "A2"),
            yougile_column="column",
            calculator_file="calculator.xlsx",
            calculator_titles=("Calculator",),
            defaults={"длина": "2000"},
        )


def test_get_product_supports_display_name_and_product_id():
    product = registry.get_product(registry.PRODUCT_BALCONIES)

    assert product.product_id == "balconies"
    assert registry.get_product("balconies") is product
