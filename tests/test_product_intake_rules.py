from bot.products import intake_rules, registry


def test_ac_boxes_missing_rules_require_facade_for_extension():
    missing = intake_rules.missing_for_confirmation(
        {
            "product_type": registry.PRODUCT_AC_BOXES,
            "params": {
                "ширина": "900",
                "высота": "600",
                "глубина": "550",
                "цвет": "7024",
                "тип_короба": "с удлинителем",
            },
            "object_name": "ЖК Тест",
            "client_name": "ООО Ромашка",
            "quantity": 2,
            "delivery_date": "20.05.2026",
            "delivery_city": "Хабаровск",
        }
    )

    assert missing == ["толщина_фасада", "толщина_кассеты"]


def test_ac_boxes_missing_rules_default_variant_to_extension():
    missing = intake_rules.missing_for_confirmation(
        {
            "product_type": registry.PRODUCT_AC_BOXES,
            "params": {
                "ширина": "900",
                "высота": "600",
                "глубина": "550",
                "цвет": "7024",
            },
            "object_name": "ЖК Тест",
            "client_name": "ООО Ромашка",
            "quantity": 2,
            "delivery_date": "20.05.2026",
            "delivery_city": "Хабаровск",
        }
    )

    assert missing == ["толщина_фасада", "толщина_кассеты"]


def test_ac_boxes_build_excel_params_creates_position_and_normalizes_color():
    params = intake_rules.build_excel_params(
        {
            "product_type": registry.PRODUCT_AC_BOXES,
            "params": {
                "ширина": "900",
                "высота": "600",
                "глубина": "550",
                "цвет": "шоколад",
            "тип_короба": "без удлинителя",
            "толщина_кассеты": "0.8",
            },
            "quantity": 20,
        }
    )

    assert params is not None
    assert params["количество"] == "20"
    assert params["positions"][0] == {
        "variant": "without_extension",
        "width": "900",
        "height": "600",
        "depth": "550",
        "color": "8017",
            "quantity": "20",
            "facade_thickness": None,
            "cassette_thickness": "0.8",
        }


def test_ac_boxes_confirmation_blocker_only_counts_distinct_sizes():
    same_size_many_colors = {
        "product_type": registry.PRODUCT_AC_BOXES,
        "params": {
            "positions": [
                {
                    "width": "900",
                    "height": "600",
                    "depth": "550",
                    "color": color,
                    "quantity": "1",
                    "variant": "without_extension",
                }
                for color in ("7024", "9003", "8017", "9005")
            ]
        },
    }
    too_many_sizes = {
        "product_type": registry.PRODUCT_AC_BOXES,
        "params": {
            "positions": [
                {
                    "width": str(900 + index),
                    "height": "600",
                    "depth": "550",
                    "color": "7024",
                    "quantity": "1",
                    "variant": "without_extension",
                }
                for index in range(4)
            ]
        },
    }

    assert intake_rules.confirmation_blocker(same_size_many_colors) is None
    assert intake_rules.confirmation_blocker(too_many_sizes) == intake_rules.TOO_MANY_AC_BOX_POSITIONS


def test_ac_boxes_set_variant_clears_facade_only_without_extension():
    params = intake_rules.set_ac_box_variant({"толщина_фасада": "300"}, "без удлинителя")
    assert params == {"тип_короба": "without_extension"}

    params = intake_rules.set_ac_box_variant({"толщина_фасада": "300"}, "с удлинителем")
    assert params == {"толщина_фасада": "300", "тип_короба": "with_extension"}


def test_ac_boxes_variant_buttons_are_registered_as_field_options():
    option = intake_rules.option_for_missing(["тип_короба"])

    assert option is not None
    assert option.field_name == "тип_короба"
    assert [choice.label for choice in option.choices] == ["С удлинителем", "Без удлинителя"]
    assert intake_rules.option_value_from_callback("ac_box_variant_without_extension") == "without_extension"
    assert intake_rules.option_value_from_callback("edit_ac_box_variant_with_extension") == "with_extension"


def test_ac_boxes_illustration_is_owned_by_product_rules(monkeypatch, tmp_path):
    illustration = tmp_path / "ac-box.png"
    illustration.write_bytes(b"png")
    monkeypatch.setattr(intake_rules, "AC_BOX_ILLUSTRATION", illustration)

    assert intake_rules.illustration_for_missing(
        registry.PRODUCT_AC_BOXES,
        ["delivery_city", "ширина"],
    ) == illustration
    assert intake_rules.illustration_for_missing(registry.PRODUCT_BALCONIES, ["ширина"]) is None
    assert intake_rules.illustration_for_missing(registry.PRODUCT_AC_BOXES, ["delivery_city"]) == illustration
    assert intake_rules.illustration_for_missing(registry.PRODUCT_AC_BOXES, []) is None


def test_flexible_borders_use_bordure_illustration_and_supported_thicknesses(monkeypatch, tmp_path):
    illustration = tmp_path / "bordure.jpg"
    illustration.write_bytes(b"jpg")
    monkeypatch.setattr(intake_rules, "BORDURE_ILLUSTRATION", illustration)

    assert intake_rules.illustration_for_missing(
        registry.PRODUCT_FLEXIBLE_BORDERS,
        ["толщина_профиля"],
    ) == illustration
    assert intake_rules.BORDURE_PROFILE_THICKNESS_OPTIONS == {
        "1.2": "2.4",
        "1": "2",
        "0.75": "1.5",
        "0.65": "1.3",
    }
