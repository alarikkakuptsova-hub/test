from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from bot.products.colors import normalize_color


BoxVariant = Literal["with_extension", "without_extension"]


@dataclass(frozen=True)
class ACBoxPosition:
    width: str
    height: str
    depth: str
    color: str
    quantity: str
    variant: BoxVariant = "with_extension"
    facade_thickness: str | None = None
    cassette_thickness: str = "0.8"


@dataclass(frozen=True)
class ACBoxPositionSplit:
    calculation_positions: tuple[ACBoxPosition, ...]
    kp_extra_positions: tuple[ACBoxPosition, ...]
    distinct_size_count: int


WITHOUT_EXTENSION_CELLS: tuple[dict[str, str], ...] = (
    {
        "height": "C3",
        "depth": "C4",
        "width": "C5",
        "facade_thickness": "C6",
        "cassette_thickness": "C8",
        "color": "C11",
        "quantity": "C14",
        "unit_price": "C13",
        "total": "C15",
    },
    {
        "height": "C35",
        "depth": "C36",
        "width": "C37",
        "facade_thickness": "C38",
        "cassette_thickness": "C40",
        "color": "C43",
        "quantity": "C46",
        "unit_price": "C45",
        "total": "C47",
    },
    {
        "height": "C67",
        "depth": "C68",
        "width": "C69",
        "facade_thickness": "C70",
        "cassette_thickness": "C72",
        "color": "C75",
        "quantity": "C78",
        "unit_price": "C77",
        "total": "C79",
    },
)

WITH_EXTENSION_CELLS: tuple[dict[str, str], ...] = (
    {
        "height": "C3",
        "depth": "C4",
        "width": "C5",
        "facade_thickness": "C6",
        "cassette_thickness": "C8",
        "color": "C11",
        "quantity": "C14",
        "unit_price": "C13",
        "total": "C15",
    },
    {
        "height": "C36",
        "depth": "C37",
        "width": "C38",
        "facade_thickness": "C39",
        "cassette_thickness": "C41",
        "color": "C44",
        "quantity": "C47",
        "unit_price": "C46",
        "total": "C48",
    },
    {
        "height": "C69",
        "depth": "C70",
        "width": "C71",
        "facade_thickness": "C72",
        "cassette_thickness": "C74",
        "color": "C77",
        "quantity": "C80",
        "unit_price": "C79",
        "total": "C81",
    },
)


def build_single_position(params: dict[str, Any], quantity: Any) -> ACBoxPosition | None:
    width = params.get("ширина")
    height = params.get("высота")
    depth = params.get("глубина")
    color = params.get("цвет")
    if not all((width, height, depth, color, quantity)):
        return None
    variant = normalize_variant(params.get("тип_короба") or params.get("тип"))
    facade_thickness = params.get("толщина_фасада")
    cassette_thickness = params.get("толщина_кассеты") or "0.8"
    return ACBoxPosition(
        width=str(width),
        height=str(height),
        depth=str(depth),
        color=normalize_color(str(color)) or str(color),
        quantity=str(quantity),
        variant=variant,
        facade_thickness=str(facade_thickness) if facade_thickness not in (None, "") else None,
        cassette_thickness=str(cassette_thickness).replace(",", "."),
    )


def normalize_variant(value: Any) -> BoxVariant:
    text = str(value or "").casefold()
    if text == "without_extension":
        return "without_extension"
    if text == "with_extension":
        return "with_extension"
    if "без" in text and "удлин" in text:
        return "without_extension"
    return "with_extension"


def cells_for_variant(variant: BoxVariant) -> tuple[dict[str, str], ...]:
    if variant == "without_extension":
        return WITHOUT_EXTENSION_CELLS
    return WITH_EXTENSION_CELLS


def split_positions_for_calculation(positions: list[ACBoxPosition]) -> ACBoxPositionSplit:
    representatives: list[ACBoxPosition] = []
    extras: list[ACBoxPosition] = []
    seen: set[tuple[str, str, str, BoxVariant, str | None]] = set()
    for position in positions:
        key = position_size_key(position)
        if key in seen:
            extras.append(position)
            continue
        seen.add(key)
        representatives.append(position)
    return ACBoxPositionSplit(
        calculation_positions=tuple(representatives[:3]),
        kp_extra_positions=tuple(extras),
        distinct_size_count=len(seen),
    )


def position_size_key(position: ACBoxPosition) -> tuple[str, str, str, BoxVariant, str | None]:
    facade = None if position.variant == "without_extension" else position.facade_thickness
    return (position.width, position.height, position.depth, position.variant, facade)
