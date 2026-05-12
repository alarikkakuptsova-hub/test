from __future__ import annotations

from bot.products.colors import normalize_color


def test_normalize_color_accepts_ral_codes() -> None:
    assert normalize_color("RAL 7024") == "7024"
    assert normalize_color("7024") == "7024"
    assert normalize_color("цвет 9005") == "9005"


def test_normalize_color_maps_common_voice_names() -> None:
    assert normalize_color("графит") == "7024"
    assert normalize_color("белый") == "9003"
    assert normalize_color("шоколад") == "8017"
    assert normalize_color("чёрный") == "9005"
    assert normalize_color("черный") == "9005"
    assert normalize_color("сигнально-белый") == "9003"


def test_normalize_color_returns_none_for_unknown_name() -> None:
    assert normalize_color("сложный цвет заказчика") is None
