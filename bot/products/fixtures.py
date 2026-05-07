from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from bot.products import registry


PARAM_EXAMPLES: dict[str, str] = {
    "длина": "2000",
    "высота": "1200",
    "ширина": "800",
    "глубина": "600",
    "материал": "черный металл",
    "цвет": "9005",
}


@dataclass(frozen=True)
class ProductIntakeFixture:
    product: registry.ProductConfig
    text: str
    expected_params: dict[str, str]


def build_product_intake_fixtures(
    products: Iterable[registry.ProductConfig] = registry.PRODUCTS,
) -> tuple[ProductIntakeFixture, ...]:
    fixtures: list[ProductIntakeFixture] = []
    for product in products:
        params = _required_param_examples(product)
        param_text = " ".join(f"{_field_label(name)}: {value}." for name, value in params.items())
        text = (
            f"Тип продукта: {product.display_name}. "
            "Объект: ЖК Автотест. "
            "Клиент: ООО Автотест. "
            "Телефон: +79991234567. "
            "Количество: 3. "
            "Желаемая дата поставки: 20.05.2026. "
            "Город поставки: Хабаровск. "
            f"{param_text}"
        )
        fixtures.append(ProductIntakeFixture(product=product, text=text, expected_params=params))
    return tuple(fixtures)


def _required_param_examples(product: registry.ProductConfig) -> dict[str, str]:
    missing_examples = [name for name in product.required_params if name not in PARAM_EXAMPLES]
    if missing_examples:
        raise registry.ProductConfigError(
            f"missing generated fixture examples for {product.product_id}: {missing_examples}"
        )
    return {name: PARAM_EXAMPLES[name] for name in product.required_params}


def _field_label(param_name: str) -> str:
    labels: dict[str, str] = {
        "длина": "Длина",
        "высота": "Высота",
        "ширина": "Ширина",
        "глубина": "Глубина",
        "материал": "Материал",
        "цвет": "Цвет",
    }
    return labels.get(param_name, param_name)
