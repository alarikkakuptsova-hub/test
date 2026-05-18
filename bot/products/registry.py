from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


class ProductConfigError(ValueError):
    pass


PRODUCT_REECHED_FACADES = "Реечные фасады"
PRODUCT_REECHED_CEILINGS = "Реечные потолки"
PRODUCT_BALCONIES = "Ограждения для застеклённых лоджий"
PRODUCT_AC_BOXES = "Короба кондиционеров"
PRODUCT_SMOKE_PASSAGES = "Ограждения для незадымляемых переходов"
PRODUCT_FLEXIBLE_BORDERS = "Гибкие бордюры"
DEFAULT_PRODUCT_ID = "balconies"


@dataclass(frozen=True)
class LengthRoutingRule:
    param_name: str
    threshold_mm: int
    target_product_id: str


@dataclass(frozen=True)
class ProductConfig:
    product_id: str
    display_name: str
    version: int
    aliases: tuple[str, ...]
    historical_names: tuple[str, ...]
    required_params: tuple[str, ...]
    param_map: dict[str, tuple[str, str]]
    delivery_city_cell: tuple[str, str]
    yougile_column: str
    calculator_file: str
    calculator_titles: tuple[str, ...]
    calculator_variants: dict[str, str] = field(default_factory=dict)
    defaults: dict[str, Any] = field(default_factory=dict)
    quantity_param: str | None = None
    normalize_length_param: str | None = None
    length_routing: LengthRoutingRule | None = None
    defaults_confirmation_fields: tuple[str, ...] = ()
    critical_fields: frozenset[str] = field(
        default_factory=lambda: frozenset({"delivery_date", "client_name"})
    )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not re.match(r"^[a-z][a-z0-9_]+$", self.product_id):
            raise ProductConfigError(f"product_id must be snake_case ASCII: {self.product_id!r}")
        if self.version < 1:
            raise ProductConfigError(f"version must be positive for {self.product_id}")
        if not self.display_name:
            raise ProductConfigError("display_name is empty")
        if not self.required_params:
            raise ProductConfigError(f"required_params is empty for {self.product_id}")
        for param_name in self.required_params:
            if param_name not in self.param_map:
                raise ProductConfigError(
                    f"required param '{param_name}' has no Excel mapping for {self.product_id}"
                )
        if not self.delivery_city_cell or len(self.delivery_city_cell) != 2:
            raise ProductConfigError(f"delivery_city_cell is invalid for {self.product_id}")
        if not self.yougile_column:
            raise ProductConfigError(f"yougile_column is empty for {self.product_id}")
        if not self.calculator_file:
            raise ProductConfigError(f"calculator_file is empty for {self.product_id}")
        for variant_name, variant_file in self.calculator_variants.items():
            if not variant_name:
                raise ProductConfigError(f"calculator variant name is empty for {self.product_id}")
            if not variant_file:
                raise ProductConfigError(
                    f"calculator variant file is empty for {self.product_id}: {variant_name}"
                )
        if not self.calculator_titles:
            raise ProductConfigError(f"calculator_titles is empty for {self.product_id}")
        conflicts = set(self.defaults) & set(self.required_params)
        if conflicts:
            raise ProductConfigError(
                f"defaults conflict with required_params for {self.product_id}: {sorted(conflicts)}"
            )
        if self.quantity_param is not None and self.quantity_param not in self.param_map:
            raise ProductConfigError(
                f"quantity_param has no Excel mapping for {self.product_id}: {self.quantity_param}"
            )
        if self.normalize_length_param is not None and self.normalize_length_param not in self.param_map:
            raise ProductConfigError(
                f"normalize_length_param has no Excel mapping for {self.product_id}: {self.normalize_length_param}"
            )
        for default_field in self.defaults_confirmation_fields:
            if default_field not in self.defaults:
                raise ProductConfigError(
                    f"defaults confirmation field '{default_field}' has no default for {self.product_id}"
                )


PRODUCTS: tuple[ProductConfig, ...] = (
    ProductConfig(
        product_id="reeched_facades",
        display_name=PRODUCT_REECHED_FACADES,
        version=1,
        aliases=("реечные фасады", "фасады"),
        historical_names=(),
        required_params=("длина", "высота", "материал"),
        param_map={
            "длина": ("КП", "B5"),
            "высота": ("КП", "B6"),
            "материал": ("КП", "B7"),
        },
        delivery_city_cell=("Фасады", "C2"),
        yougile_column="a4e0fe0c-a6cc-43f0-b0dd-1758e9c60d26",
        calculator_file="КАЛЬКУЛЯТОР фасады с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж v3.xlsx",
        calculator_titles=("Реечный фасад и профнастил +КП (для клиентов и менеджеров)",),
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
    ProductConfig(
        product_id="reeched_ceilings",
        display_name=PRODUCT_REECHED_CEILINGS,
        version=1,
        aliases=("реечные потолки", "потолки"),
        historical_names=(),
        required_params=("длина", "ширина", "цвет"),
        param_map={
            "длина": ("КП", "B5"),
            "ширина": ("КП", "B6"),
            "цвет": ("КП", "B7"),
        },
        delivery_city_cell=("Потолки", "C2"),
        yougile_column="8dff1230-29d0-4c15-84af-5ae2059419e8",
        calculator_file="КАЛЬКУЛЯТОР потолки с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж V6 Редактируемый.xlsx",
        calculator_titles=("Реечный потолок Т-профиль +КП (для клиентов и менеджеров)",),
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
    ProductConfig(
        product_id="balconies",
        display_name=PRODUCT_BALCONIES,
        version=1,
        aliases=(
            "ограждения для застеклённых лоджий",
            "ограждения для застекленных лоджий",
            "балконы / ограждения",
            "балконные ограждения",
            "балконное ограждение",
            "ограждения лоджий",
            "ограждения балконов",
            "балконы",
            "балкон",
            "ограждения",
        ),
        historical_names=("Балконы / ограждения",),
        required_params=("длина",),
        param_map={
            "длина": ("Балконы", "C4"),
            "высота_общая": ("Балконы", "C5"),
            "цвет": ("Балконы", "C10"),
            "количество": ("Балконы", "C15"),
        },
        delivery_city_cell=("Балконы", "B1"),
        yougile_column="86808840-3106-4634-a46b-97d3ca168940",
        calculator_file="Калькуляция_балконные_ограждения_для застекленных лоджий+ЧМ+_КП_новое 2026.xlsx",
        calculator_variants={
            "до_4000": "Калькуляция_балконные_ограждения_для застекленных лоджий+ЧМ+_КП_новое 2026.xlsx",
            "более_4000": "Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx",
        },
        calculator_titles=(
            "Калькуляция_балконные_ограждения_для застекленных лоджий",
            "Балконные ограждения (застекленные лоджии)",
        ),
        defaults={"высота_общая": "1250", "цвет": "9005"},
        quantity_param="количество",
        normalize_length_param="длина",
        length_routing=LengthRoutingRule(
            param_name="длина",
            threshold_mm=4000,
            target_product_id="smoke_passages",
        ),
        defaults_confirmation_fields=("высота_общая", "цвет"),
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
    ProductConfig(
        product_id="ac_boxes",
        display_name=PRODUCT_AC_BOXES,
        version=1,
        aliases=(
            "короба кондиционеров",
            "короба для кондиционеров",
            "короб для кондиционера",
            "короб кондиционера",
            "короб под кондиционер",
            "короб для наружного блока кондиционера",
            "короб для внешнего блока кондиционера",
            "декоративный короб для кондиционера",
            "защитный короб для кондиционера",
            "защитно-декоративный короб для кондиционера",
            "фасадный короб для кондиционера",
            "короба",
        ),
        historical_names=(),
        required_params=("ширина", "высота", "глубина", "цвет", "тип_короба"),
        param_map={
            "ширина": ("Короба", "C5"),
            "высота": ("Короба", "C3"),
            "глубина": ("Короба", "C4"),
            "цвет": ("Короба", "C11"),
            "тип_короба": ("Короба", "B2"),
        },
        delivery_city_cell=("Короба", "B1"),
        yougile_column="9cb0136b-aba1-4d4a-910c-4e9ab8ef0578",
        calculator_file="Калькуляция короба кондиционеров +КП автомат С УДЛИНИТЕЛЕМ V2.xlsx",
        calculator_variants={
            "с_удлинителем": "Калькуляция короба кондиционеров +КП автомат С УДЛИНИТЕЛЕМ V2.xlsx",
            "без_удлинителя": "Калькуляция короба кондиционеров +КП автомат БЕЗ УДЛИНИТЕЛЯ V2.xlsx",
        },
        calculator_titles=("Короба кондиционеров + КП автомат",),
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
    ProductConfig(
        product_id="smoke_passages",
        display_name=PRODUCT_SMOKE_PASSAGES,
        version=1,
        aliases=(
            "ограждения для незадымляемых переходов",
            "ограждения незадымляемых переходов",
            "незадымляемые переходы",
            "переходы",
        ),
        historical_names=("Незадымляемые переходы",),
        required_params=("длина",),
        param_map={
            "длина": ("Балконы", "C4"),
            "высота_общая": ("Балконы", "C5"),
            "цвет": ("Балконы", "C13"),
            "количество": ("Балконы", "C17"),
        },
        delivery_city_cell=("Балконы", "D1"),
        yougile_column="86808840-3106-4634-a46b-97d3ca168940",
        calculator_file="Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx",
        calculator_titles=("Ограждения незадымляемых переходов КП + Спецка",),
        defaults={"высота_общая": "1250", "цвет": "9005"},
        quantity_param="количество",
        normalize_length_param="длина",
        defaults_confirmation_fields=("высота_общая", "цвет"),
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
    ProductConfig(
        product_id="flexible_borders",
        display_name=PRODUCT_FLEXIBLE_BORDERS,
        version=1,
        aliases=(
            "гибкие бордюры",
            "гибкий бордюр",
            "гнутый профиль",
            "гнутые профили",
            "профиль гнутый",
            "l-бордюр",
            "л-бордюр",
            "т-бордюр",
            "t-бордюр",
            "бордюр под брусчатку",
            "гибкий бордюр под брусчатку",
        ),
        historical_names=(),
        required_params=("длина", "высота"),
        param_map={
            "длина": ("Бордюры", "C3"),
            "рабочая_длина_профиля": ("Бордюры", "C5"),
            "высота": ("Бордюры", "C6"),
            "длина_монтажной_части": ("Бордюры", "C7"),
            "толщина_профиля": ("Бордюры", "C8"),
            "тип_покрытия": ("Бордюры", "C10"),
            "t_количество": ("Бордюры", "C3"),
            "t_рабочая_длина_профиля": ("Бордюры", "C4"),
            "t_высота": ("Бордюры", "C5"),
            "место_под_покрытие": ("Бордюры", "C6"),
        },
        delivery_city_cell=("Бордюры", "B1"),
        yougile_column="0058a689-d7aa-4b3a-8363-9596490dfac6",
        calculator_file="Калькулятор бордюры L-тип + КП автомат.xlsx",
        calculator_titles=("Гибкие бордюры +КП автомат",),
        calculator_variants={
            "l_bordure": "Калькулятор бордюры L-тип + КП автомат.xlsx",
            "t_bordure": "Калькулятор Т-бордюры + КП автомат.xlsx",
        },
        defaults={
            "рабочая_длина_профиля": "1200",
            "длина_монтажной_части": "70",
            "место_под_покрытие": "70",
            "толщина_профиля": "1.2",
            "тип_покрытия": "ОЦИНКОВАННЫЙ",
        },
        normalize_length_param="длина",
        critical_fields=frozenset({"delivery_date", "client_name"}),
    ),
)


def validate_registry(products: tuple[ProductConfig, ...] = PRODUCTS) -> None:
    product_ids: set[str] = set()
    display_names: set[str] = set()
    aliases: dict[str, str] = {}
    historical_names: dict[str, str] = {}
    for product in products:
        if product.product_id in product_ids:
            raise ProductConfigError(f"duplicate product_id: {product.product_id}")
        product_ids.add(product.product_id)
        if product.display_name in display_names:
            raise ProductConfigError(f"duplicate display_name: {product.display_name}")
        display_names.add(product.display_name)
        for alias in product.aliases:
            normalized = _normalize_alias(alias)
            owner = aliases.get(normalized)
            if owner is not None and owner != product.product_id:
                raise ProductConfigError(
                    f"alias {alias!r} belongs to both {owner} and {product.product_id}"
                )
            aliases[normalized] = product.product_id
        for historical_name in product.historical_names:
            normalized = _normalize_alias(historical_name)
            owner = historical_names.get(normalized)
            if owner is not None and owner != product.product_id:
                raise ProductConfigError(
                    f"historical name {historical_name!r} belongs to both {owner} and {product.product_id}"
                )
            alias_owner = aliases.get(normalized)
            if alias_owner is not None and alias_owner != product.product_id:
                raise ProductConfigError(
                    f"historical name {historical_name!r} conflicts with alias of {alias_owner}"
                )
            historical_names[normalized] = product.product_id
    for product in products:
        if product.length_routing and product.length_routing.target_product_id not in product_ids:
            raise ProductConfigError(
                f"length routing target is unknown for {product.product_id}: "
                f"{product.length_routing.target_product_id}"
            )


def get_product(product_type: str) -> ProductConfig:
    for product in PRODUCTS:
        if product.display_name == product_type or product.product_id == product_type:
            return product
    raise KeyError(product_type)


def get_default_product() -> ProductConfig:
    return get_product(DEFAULT_PRODUCT_ID)


def _normalize_alias(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


validate_registry()

PARAM_MAP: dict[str, dict[str, tuple[str, str]]] = {
    product.display_name: product.param_map for product in PRODUCTS
}
REQUIRED_PARAMS: dict[str, list[str]] = {
    product.display_name: list(product.required_params) for product in PRODUCTS
}
PRODUCT_ALIASES: dict[str, tuple[str, ...]] = {
    product.display_name: product.aliases for product in PRODUCTS
}
HISTORICAL_PRODUCT_NAMES: dict[str, str] = {
    historical_name: product.display_name
    for product in PRODUCTS
    for historical_name in product.historical_names
}
CALCULATOR_FILES: dict[str, str] = {
    product.display_name: product.calculator_file for product in PRODUCTS
}
CALCULATOR_VARIANTS: dict[str, dict[str, str]] = {
    product.display_name: dict(product.calculator_variants) for product in PRODUCTS
}
DELIVERY_CITY_CELLS: dict[str, tuple[str, str]] = {
    product.display_name: product.delivery_city_cell for product in PRODUCTS
}
COLUMN_MAP: dict[str, str] = {
    product.display_name: product.yougile_column for product in PRODUCTS
}
CALCULATOR_CARD_TITLES: dict[str, tuple[str, ...]] = {
    product.display_name: product.calculator_titles for product in PRODUCTS
}

# Public shape sanity check for static analyzers and contract tests.
_REGISTRY_EXPORTS: dict[str, Any] = {
    "param_map": PARAM_MAP,
    "required_params": REQUIRED_PARAMS,
    "product_aliases": PRODUCT_ALIASES,
    "calculator_files": CALCULATOR_FILES,
    "calculator_variants": CALCULATOR_VARIANTS,
    "delivery_city_cells": DELIVERY_CITY_CELLS,
    "column_map": COLUMN_MAP,
    "calculator_card_titles": CALCULATOR_CARD_TITLES,
}
