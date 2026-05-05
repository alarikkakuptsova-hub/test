import pytest

from bot.services import llm


def test_all_products_in_param_map():
    assert set(llm.PARAM_MAP) == {
        llm.PRODUCT_REECHED_FACADES,
        llm.PRODUCT_REECHED_CEILINGS,
        llm.PRODUCT_BALCONIES,
        llm.PRODUCT_AC_BOXES,
        llm.PRODUCT_SMOKE_PASSAGES,
    }


def test_param_map_structure():
    for product_params in llm.PARAM_MAP.values():
        for cell_ref in product_params.values():
            assert isinstance(cell_ref, tuple)
            assert len(cell_ref) == 2
            assert all(isinstance(item, str) for item in cell_ref)


@pytest.mark.asyncio
async def test_extract_params_mock(monkeypatch):
    async def _run():
        return await llm.extract_params("test text")

    monkeypatch.setattr(
        llm,
        "_call_ollama",
        lambda text, product_type=None: """
```json
{"product_type":"Балконы / ограждения","params":{"длина":"2000","высота":"900"},"missing":["материал"],"client_name":"Иван","client_phone":"+79990000000"}
```
""".strip(),
    )

    result = await _run()

    assert result == {
        "product_type": "Балконы / ограждения",
        "params": {"длина": "2000", "высота": "900"},
        "missing": ["материал"],
        "client_name": "Иван",
        "client_phone": "+79990000000",
        "object_name": None,
        "quantity": None,
    }


@pytest.mark.asyncio
async def test_extract_params_invalid_json(monkeypatch):
    monkeypatch.setattr(llm, "_call_ollama", lambda text, product_type=None: "not json")

    result = await llm.extract_params("test text")

    assert result == {
        "product_type": None,
        "params": {},
        "missing": [],
        "client_name": None,
        "client_phone": None,
        "object_name": None,
        "quantity": None,
    }
