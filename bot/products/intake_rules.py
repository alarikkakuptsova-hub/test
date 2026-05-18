from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bot.products import ac_boxes, registry
from bot.products.colors import normalize_color


TOO_MANY_AC_BOX_POSITIONS = "too_many_ac_box_positions"
AC_BOX_ILLUSTRATION = Path(__file__).parent.parent.parent / "calculators" / "Размеры корзины кондиционера.png"
BORDURE_ILLUSTRATION = Path(__file__).parent.parent.parent / "calculators" / "Bordure.jpg"
AC_BOX_DIMENSION_FIELDS = frozenset({"размеры_короба", "ширина", "высота", "глубина"})
BORDURE_PROFILE_THICKNESS_OPTIONS: dict[str, str] = {
    "1.2": "2.4",
    "1": "2",
    "0.75": "1.5",
    "0.65": "1.3",
}
BORDURE_DEFAULT_THICKNESS = "1.2"


@dataclass(frozen=True)
class FieldOptionChoice:
    label: str
    value: str
    callback_data: str
    edit_callback_data: str


@dataclass(frozen=True)
class FieldOptions:
    field_name: str
    prompt: str
    missing_notice: str | None
    choices: tuple[FieldOptionChoice, ...]


@dataclass(frozen=True)
class ProductIntakeRules:
    missing_for_confirmation: Any
    build_excel_params: Any
    render_order_summary: Any
    confirmation_blocker: Any
    field_options: tuple[FieldOptions, ...] = ()


def missing_for_confirmation(data: dict[str, Any]) -> list[str] | None:
    rules = _rules_for(data)
    if rules is None:
        return None
    return rules.missing_for_confirmation(data)


def build_excel_params(data: dict[str, Any]) -> dict[str, Any] | None:
    rules = _rules_for(data)
    if rules is None:
        return None
    return rules.build_excel_params(data)


def render_order_summary(data: dict[str, Any]) -> str | None:
    rules = _rules_for(data)
    if rules is None:
        return None
    return rules.render_order_summary(data)


def confirmation_blocker(data: dict[str, Any]) -> str | None:
    rules = _rules_for(data)
    if rules is None:
        return None
    return rules.confirmation_blocker(data)


def option_for_missing(missing: list[str]) -> FieldOptions | None:
    missing_set = set(missing)
    for rules in PRODUCT_RULES.values():
        for option in rules.field_options:
            if option.field_name in missing_set:
                return option
    return None


def options_for_missing(missing: list[str]) -> list[FieldOptions]:
    """Every button-driven field that is still missing, so all keyboards stay clickable."""
    missing_set = set(missing)
    found: list[FieldOptions] = []
    seen: set[str] = set()
    for rules in PRODUCT_RULES.values():
        for option in rules.field_options:
            if option.field_name in missing_set and option.field_name not in seen:
                seen.add(option.field_name)
                found.append(option)
    return found


def option_for_field(field_name: str) -> FieldOptions | None:
    for rules in PRODUCT_RULES.values():
        for option in rules.field_options:
            if option.field_name == field_name:
                return option
    return None


def option_value_from_callback(callback_data: str) -> str | None:
    for rules in PRODUCT_RULES.values():
        for option in rules.field_options:
            for choice in option.choices:
                if callback_data in (choice.callback_data, choice.edit_callback_data):
                    return choice.value
    return None


def option_label_for_value(field_name: str, value: str) -> str | None:
    option = option_for_field(field_name)
    if option is None:
        return None
    for choice in option.choices:
        if choice.value == value:
            return choice.label.replace("Оставить ", "")
    return None


def option_label_from_callback(callback_data: str) -> str | None:
    for rules in PRODUCT_RULES.values():
        for option in rules.field_options:
            for choice in option.choices:
                if callback_data in (choice.callback_data, choice.edit_callback_data):
                    return choice.label.replace("Оставить ", "")
    return None


def always_options_for_data(data: dict[str, Any]) -> list[FieldOptions]:
    if data.get("product_type") != registry.PRODUCT_FLEXIBLE_BORDERS:
        return []
    return [
        option
        for field_name in ("тип_бордюра", "толщина_профиля")
        if (option := option_for_field(field_name)) is not None
    ]


def illustration_for_missing(product_type: str | None, missing: list[str]) -> Path | None:
    if product_type == registry.PRODUCT_FLEXIBLE_BORDERS:
        if missing and BORDURE_ILLUSTRATION.exists():
            return BORDURE_ILLUSTRATION
    if product_type != registry.PRODUCT_AC_BOXES:
        return None
    if not missing:
        return None
    if not AC_BOX_ILLUSTRATION.exists():
        return None
    return AC_BOX_ILLUSTRATION


def ac_box_variant_switch_allowed(data: dict[str, Any]) -> bool:
    """Whether the one-tap «Без удлинителя» switch must stay available.

    True while the AC-box variant is still the auto-applied default and the
    manager has not explicitly confirmed a variant. This keeps the switch
    clickable across every clarification round, not just the first prompt.
    """
    if data.get("product_type") != registry.PRODUCT_AC_BOXES:
        return False
    if not data.get("ac_box_variant_defaulted"):
        return False
    params = data.get("params") or {}
    variant_raw = params.get("тип_короба") or params.get("тип")
    return ac_boxes.normalize_variant(variant_raw) == "with_extension"


def set_ac_box_variant(params: dict[str, Any], variant: str) -> dict[str, Any]:
    updated = dict(params)
    normalized = ac_boxes.normalize_variant(variant)
    updated["тип_короба"] = normalized
    if normalized == "without_extension":
        updated.pop("толщина_фасада", None)
    return updated


def set_ac_box_cassette_thickness(params: dict[str, Any], value: str) -> dict[str, Any]:
    updated = dict(params)
    updated["толщина_кассеты"] = str(value).strip().replace(",", ".") or "0.8"
    return updated


def set_flexible_bordure_variant(params: dict[str, Any], variant: str) -> dict[str, Any]:
    updated = dict(params)
    normalized = "t_bordure" if str(variant).casefold() in {"t_bordure", "т-бордюр", "t-бордюр"} else "l_bordure"
    updated["тип_бордюра"] = normalized
    if normalized == "t_bordure":
        if updated.get("длина") and not updated.get("рабочая_длина_профиля"):
            updated["рабочая_длина_профиля"] = updated["длина"]
        updated.pop("длина", None)
    return updated


def set_flexible_bordure_thickness(params: dict[str, Any], value: str) -> dict[str, Any]:
    normalized = str(value).strip().replace(",", ".") or BORDURE_DEFAULT_THICKNESS
    updated = dict(params)
    updated["толщина_профиля"] = normalized
    return updated


def position_to_mapping(position: ac_boxes.ACBoxPosition) -> dict[str, str | None]:
    return {
        "variant": position.variant,
        "width": position.width,
        "height": position.height,
        "depth": position.depth,
        "color": position.color,
        "quantity": position.quantity,
        "facade_thickness": position.facade_thickness,
        "cassette_thickness": position.cassette_thickness,
    }


def variant_label(variant: str) -> str:
    if variant == "without_extension":
        return "Без удлинителя"
    return "С удлинителем"


def positions_from_params(params: dict[str, Any]) -> list[ac_boxes.ACBoxPosition]:
    raw_positions = params.get("positions")
    if not isinstance(raw_positions, list):
        return []
    positions: list[ac_boxes.ACBoxPosition] = []
    common_cassette_thickness = params.get("толщина_кассеты") or "0.8"
    for raw in raw_positions:
        if not isinstance(raw, dict):
            continue
        if not all(raw.get(key) for key in ("width", "height", "depth", "color", "quantity")):
            continue
        positions.append(
            ac_boxes.ACBoxPosition(
                width=str(raw["width"]),
                height=str(raw["height"]),
                depth=str(raw["depth"]),
                color=normalize_color(str(raw["color"])) or str(raw["color"]),
                quantity=str(raw["quantity"]),
                variant=ac_boxes.normalize_variant(raw.get("variant")),
                facade_thickness=str(raw["facade_thickness"]) if raw.get("facade_thickness") else None,
                cassette_thickness=str(raw.get("cassette_thickness") or common_cassette_thickness).replace(",", "."),
            )
        )
    return positions


def _rules_for(data: dict[str, Any]) -> ProductIntakeRules | None:
    product_type = data.get("product_type")
    return PRODUCT_RULES.get(product_type) if isinstance(product_type, str) else None


def _build_ac_boxes_excel_params(data: dict[str, Any]) -> dict[str, Any]:
    params = dict(data.get("params", {}))
    params.setdefault("толщина_кассеты", "0.8")
    if data.get("quantity") is not None:
        params.setdefault("количество", str(data["quantity"]))
    position = ac_boxes.build_single_position(params, data.get("quantity"))
    if position and not params.get("positions"):
        params["positions"] = [position_to_mapping(position)]
    return params


def _render_ac_boxes_order_summary(data: dict[str, Any]) -> str:
    params = _build_ac_boxes_excel_params(data)
    positions = list(params.get("positions") or [])
    if not positions:
        position = ac_boxes.build_single_position(params, data.get("quantity"))
        if position:
            positions = [position_to_mapping(position)]

    variant_raw = params.get("тип_короба") or params.get("тип")
    variant = ac_boxes.normalize_variant(variant_raw)
    lines = [
        "Проверьте данные перед расчётом:",
        "",
        f"Продукт: {data.get('product_type')}",
        f"Тип: {variant_label(variant)}",
        f"Объект: {data.get('object_name')}",
        f"Клиент: {data.get('client_name') or 'не указан'}",
        f"Телефон: {data.get('client_phone') or 'не указан'}",
        f"Желаемая дата поставки: {data.get('delivery_date')}",
        f"Город поставки: {data.get('delivery_city')}",
    ]
    if data.get("drawing_path"):
        lines.append("Чертёж: прикреплён")
    if positions:
        lines.extend(["", "Позиции:"])
        for index, position in enumerate(positions, start=1):
            position_variant = ac_boxes.normalize_variant(position.get("variant"))
            color = normalize_color(str(position.get("color") or "")) or position.get("color")
            facade = position.get("facade_thickness")
            cassette = position.get("cassette_thickness") or params.get("толщина_кассеты") or "0.8"
            details = (
                f"{position.get('width')}×{position.get('height')}×{position.get('depth')} мм, "
                f"RAL {color}, {position.get('quantity')} шт, {variant_label(position_variant)}, "
                f"кассета металл {cassette} мм"
            )
            if position_variant == "with_extension":
                details += f", фасад (утеплитель + вент зазор) {facade} мм"
            lines.append(f"- Короб {index}: {details}")
    return "\n".join(lines)


def _ac_boxes_confirmation_blocker(data: dict[str, Any]) -> str | None:
    positions = positions_from_params(data.get("params") or {})
    if not positions:
        return None
    if ac_boxes.split_positions_for_calculation(positions).distinct_size_count > 3:
        return TOO_MANY_AC_BOX_POSITIONS
    return None


def _missing_for_ac_boxes(data: dict[str, Any]) -> list[str]:
    params = data.get("params") or {}
    missing: list[str] = []
    has_positions = _has_valid_ac_box_positions(params)
    common_required = ["object_name", "client_name", "delivery_date", "delivery_city"]
    if not has_positions:
        common_required.append("quantity")
    for required_field in common_required:
        if not data.get(required_field):
            missing.append(required_field)
    if has_positions:
        positions = params.get("positions") if isinstance(params.get("positions"), list) else []
        if not params.get("толщина_кассеты") and not all(
            isinstance(position, dict) and position.get("cassette_thickness") for position in positions
        ):
            missing.append("толщина_кассеты")
        return list(dict.fromkeys(missing))
    for param_name in ("ширина", "высота", "глубина", "цвет"):
        if not params.get(param_name):
            missing.append(param_name)
    if params.get("_dimensions_order_unconfirmed"):
        missing.append("размеры_короба")
    variant_raw = params.get("тип_короба") or params.get("тип")
    if not variant_raw:
        missing.append("толщина_фасада")
    elif ac_boxes.normalize_variant(variant_raw) == "with_extension" and not params.get("толщина_фасада"):
        missing.append("толщина_фасада")
    if not params.get("толщина_кассеты"):
        missing.append("толщина_кассеты")
    return list(dict.fromkeys(missing))


def _has_valid_ac_box_positions(params: dict[str, Any]) -> bool:
    positions = params.get("positions")
    if not isinstance(positions, list) or not positions:
        return False
    return all(_ac_box_position_mapping_is_complete(position) for position in positions[:3])


def _ac_box_position_mapping_is_complete(position: Any) -> bool:
    if not isinstance(position, dict):
        return False
    return all(position.get(key) for key in ("width", "height", "depth", "color", "quantity", "variant"))


def _missing_for_bordure_profile(data: dict[str, Any]) -> list[str]:
    params = data.get("params") or {}
    missing: list[str] = []
    for required_field in ("object_name", "client_name", "quantity", "delivery_date", "delivery_city"):
        if not data.get(required_field):
            missing.append(required_field)
    product = registry.get_product(str(data.get("product_type") or "flexible_borders"))
    required_params = list(product.required_params)
    if _flexible_bordure_variant(params) == "t_bordure":
        required_params = ["рабочая_длина_профиля", "высота"]
    for param_name in required_params:
        if not params.get(param_name):
            missing.append(param_name)
    return list(dict.fromkeys(missing))


def _flexible_bordure_variant(params: dict[str, Any]) -> str:
    return "t_bordure" if params.get("тип_бордюра") == "t_bordure" else "l_bordure"


def build_flexible_bordure_excel_params(data: dict[str, Any]) -> dict[str, Any]:
    params = dict(data.get("params") or {})
    variant = _flexible_bordure_variant(params)
    params["тип_бордюра"] = variant
    params.setdefault("длина_монтажной_части", "70")
    params.setdefault("тип_покрытия", "ОЦИНКОВАННЫЙ")
    params.setdefault("толщина_профиля", BORDURE_DEFAULT_THICKNESS)
    if variant == "t_bordure":
        params.setdefault("место_под_покрытие", "70")
        if data.get("quantity") is not None:
            params["t_количество"] = str(data["quantity"])
        if params.get("рабочая_длина_профиля"):
            params["t_рабочая_длина_профиля"] = params["рабочая_длина_профиля"]
        if params.get("высота"):
            params["t_высота"] = params["высота"]
        params.pop("длина", None)
        return params
    params.setdefault("рабочая_длина_профиля", "1200")
    params.pop("место_под_покрытие", None)
    return params


PRODUCT_RULES: dict[str, ProductIntakeRules] = {
    registry.PRODUCT_FLEXIBLE_BORDERS: ProductIntakeRules(
        missing_for_confirmation=_missing_for_bordure_profile,
        build_excel_params=build_flexible_bordure_excel_params,
        render_order_summary=lambda data: None,
        confirmation_blocker=lambda data: None,
        field_options=(
            FieldOptions(
                field_name="тип_бордюра",
                prompt="Выберите тип бордюра.",
                missing_notice=(
                    "Для расчёта гибких бордюров\n"
                    "По умолчанию выбран <b>L-бордюр</b>. Если нужен вариант под брусчатку, выберите <b>T-бордюр</b>.\n"
                    "Доступные толщины стали: <b>1,2</b>, <b>1</b>, <b>0,75</b>, <b>0,65</b> мм."
                ),
                choices=(
                    FieldOptionChoice(
                        label="L-бордюр",
                        value="l_bordure",
                        callback_data="flex_bordure_variant_l",
                        edit_callback_data="edit_flex_bordure_variant_l",
                    ),
                    FieldOptionChoice(
                        label="T-бордюр",
                        value="t_bordure",
                        callback_data="flex_bordure_variant_t",
                        edit_callback_data="edit_flex_bordure_variant_t",
                    ),
                ),
            ),
            FieldOptions(
                field_name="толщина_профиля",
                prompt="Выберите толщину стали.",
                missing_notice=None,
                choices=(
                    FieldOptionChoice(
                        label="Оставить 1,2 мм",
                        value="1.2",
                        callback_data="flex_bordure_thickness_default",
                        edit_callback_data="edit_flex_bordure_thickness_default",
                    ),
                    FieldOptionChoice(
                        label="1 мм",
                        value="1",
                        callback_data="flex_bordure_thickness_1",
                        edit_callback_data="edit_flex_bordure_thickness_1",
                    ),
                    FieldOptionChoice(
                        label="0,75 мм",
                        value="0.75",
                        callback_data="flex_bordure_thickness_075",
                        edit_callback_data="edit_flex_bordure_thickness_075",
                    ),
                    FieldOptionChoice(
                        label="0,65 мм",
                        value="0.65",
                        callback_data="flex_bordure_thickness_065",
                        edit_callback_data="edit_flex_bordure_thickness_065",
                    ),
                ),
            ),
        ),
    ),
    registry.PRODUCT_AC_BOXES: ProductIntakeRules(
        missing_for_confirmation=_missing_for_ac_boxes,
        build_excel_params=_build_ac_boxes_excel_params,
        render_order_summary=_render_ac_boxes_order_summary,
        confirmation_blocker=_ac_boxes_confirmation_blocker,
        field_options=(
            FieldOptions(
                field_name="тип_короба",
                prompt="Выберите тип короба.",
                missing_notice=(
                    "Для расчёта\n"
                    "Выберите тип удлинителя для короба кондиционера.\n"
                    "✅ <b>С удлинителем</b>  - по умолчанию\n"
                    "Он используется для зданий с навесными вентилируемыми фасадами.\n"
                    "✅ <b>Без удлинителя</b>  -  при монтаже на стену без утеплителя (бетон, кирпич)."
                ),
                choices=(
                    FieldOptionChoice(
                        label="С удлинителем",
                        value="with_extension",
                        callback_data="ac_box_variant_with_extension",
                        edit_callback_data="edit_ac_box_variant_with_extension",
                    ),
                    FieldOptionChoice(
                        label="Без удлинителя",
                        value="without_extension",
                        callback_data="ac_box_variant_without_extension",
                        edit_callback_data="edit_ac_box_variant_without_extension",
                    ),
                ),
            ),
            FieldOptions(
                field_name="толщина_кассеты",
                prompt="Толщина кассеты: оставить металл 0,8 мм или указать другую толщину?",
                missing_notice="По умолчанию тип кассеты — металл, толщина 0,8 мм. Можно оставить значение кнопкой или написать другую толщину.",
                choices=(
                    FieldOptionChoice(
                        label="Оставить 0,8 мм",
                        value="0.8",
                        callback_data="ac_box_cassette_thickness_default",
                        edit_callback_data="edit_ac_box_cassette_thickness_default",
                    ),
                ),
            ),
        ),
    ),
}
