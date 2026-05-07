from datetime import datetime, timedelta

from bot.services import sheets
from bot.services.llm import PRODUCT_SMOKE_PASSAGES


class DummyExecutable:
    def __init__(self, response, sink=None, marker=None):
        self.response = response
        self.sink = sink
        self.marker = marker

    def execute(self):
        if self.sink is not None:
            self.sink.append(self.marker)
        return self.response


class DummyValuesApi:
    def __init__(self, sink):
        self.sink = sink

    def append(self, **kwargs):
        return DummyExecutable({"updates": {"updatedRange": "План МОП по СО (копия)!A7:C7"}}, self.sink, ("append", kwargs))

    def update(self, **kwargs):
        return DummyExecutable({}, self.sink, ("update", kwargs))

    def get(self, **kwargs):
        return DummyExecutable({"values": []}, self.sink, ("values_get", kwargs))


class DummySpreadsheetsApi:
    def __init__(self, sink, get_response=None, grid_response=None):
        self.sink = sink
        self.get_response = get_response or {}
        self.grid_response = grid_response or {}

    def values(self):
        return DummyValuesApi(self.sink)

    def batchUpdate(self, **kwargs):
        return DummyExecutable({}, self.sink, ("batchUpdate", kwargs))

    def get(self, **kwargs):
        # _get_col_a_with_format passes includeGridData=True
        if kwargs.get("includeGridData"):
            return DummyExecutable(self.grid_response, self.sink, ("get_grid", kwargs))
        return DummyExecutable(self.get_response, self.sink, ("get", kwargs))


class DummyService:
    def __init__(self, sink, get_response=None, grid_response=None):
        self.api = DummySpreadsheetsApi(sink, get_response, grid_response)

    def spreadsheets(self):
        return self.api


def test_color_white():
    assert sheets.COLOR_WHITE == {"red": 1, "green": 1, "blue": 1}


def test_color_gray():
    assert sheets.COLOR_GRAY == {"red": 0.6, "green": 0.6, "blue": 0.6}


def test_color_green():
    assert sheets.COLOR_GREEN == {"red": 0.41568628, "green": 0.65882355, "blue": 0.30980393}


def test_build_product_desc_keeps_smoke_passage_name_for_google_sheets():
    desc = sheets._build_product_desc(PRODUCT_SMOKE_PASSAGES, {"длина": "4500", "количество": "10"})

    assert desc.startswith(PRODUCT_SMOKE_PASSAGES)


def test_write_kp_date_creates_hierarchy_and_paints_column_e(monkeypatch):
    calls = []
    sheet_meta = {"sheets": [{"properties": {"title": sheets.SHEET_NAME, "sheetId": 355444694}}]}
    # Simulate: Row 8 = "ЖК Тест" (bold object), no contractor yet
    grid_data = {
        "sheets": [{
            "data": [{
                "rowData": [
                    *[{} for _ in range(7)],  # rows 1–7 empty/headers
                    {"values": [{"formattedValue": "ЖК Тест", "userEnteredFormat": {"textFormat": {"bold": True}}}]},
                ]
            }]
        }]
    }
    monkeypatch.setattr(sheets, "_sheet_id", None)
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService(calls, sheet_meta, grid_data))

    row = sheets._write_kp_date_sync("ЖК Тест", "ООО Ромашка", "Балконы / ограждения", delivery_city="Хабаровск")

    assert row > 0
    update_calls = [item for item in calls if item[0] == "update"]
    assert any(call[1]["range"].endswith(f"B{row}") for call in update_calls)
    # repeatCell for КП color must use COLOR_WHITE and target column E (startColumnIndex=4)
    repeat_cell_requests = [
        req
        for (call_name, kwargs) in calls
        if call_name == "batchUpdate"
        for req in kwargs.get("body", {}).get("requests", [])
        if "repeatCell" in req
    ]
    kp_color_req = next(
        (r for r in repeat_cell_requests if r["repeatCell"]["range"].get("startColumnIndex") == 4),
        None,
    )
    assert kp_color_req is not None, "No repeatCell call targeting column E found"
    color = kp_color_req["repeatCell"]["cell"]["userEnteredFormat"]["backgroundColor"]
    assert color == sheets.COLOR_WHITE


def test_write_kp_date_returns_existing_request_row(monkeypatch):
    calls = []
    sheet_meta = {"sheets": [{"properties": {"title": sheets.SHEET_NAME, "sheetId": 355444694}}]}

    class ValuesWithRequest(DummyValuesApi):
        def get(self, **kwargs):
            return DummyExecutable({"values": [[""], [""], ["123"]]}, self.sink, ("values_get", kwargs))

    class SpreadsheetsWithRequest(DummySpreadsheetsApi):
        def values(self):
            return ValuesWithRequest(self.sink)

    class ServiceWithRequest(DummyService):
        def __init__(self, sink):
            self.api = SpreadsheetsWithRequest(sink, sheet_meta)

    monkeypatch.setattr(sheets, "_sheet_id", None)
    monkeypatch.setattr(sheets, "get_service", lambda: ServiceWithRequest(calls))

    row = sheets._write_kp_date_sync(
        "Р–Рљ РўРµСЃС‚",
        "РћРћРћ Р РѕРјР°С€РєР°",
        "Р‘Р°Р»РєРѕРЅС‹ / РѕРіСЂР°Р¶РґРµРЅРёСЏ",
        request_id=123,
    )

    assert row == 3
    assert [item[0] for item in calls] == ["get", "values_get"]


def test_mark_done_sets_green(monkeypatch):
    calls = []
    sheet_meta = {"sheets": [{"properties": {"title": sheets.SHEET_NAME, "sheetId": 355444694}}]}
    monkeypatch.setattr(sheets, "_sheet_id", None)
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService(calls, sheet_meta))

    sheets._mark_done_sync(4, 6)

    batch_call = [item for item in calls if item[0] == "batchUpdate"][0]
    color = batch_call[1]["body"]["requests"][0]["repeatCell"]["cell"]["userEnteredFormat"]["backgroundColor"]
    assert color == sheets.COLOR_GREEN


def test_get_digest_rows_groups_rows(monkeypatch):
    today = datetime.now().date()
    overdue = (today - timedelta(days=1)).strftime("%d.%m.%Y")
    today_str = today.strftime("%d.%m.%Y")
    response = {
        "sheets": [
            {
                "data": [
                    {
                        "rowData": [
                            *[{"values": []} for _ in range(6)],
                            {
                                "values": [
                                    {"formattedValue": "СО\nКонтрагент\nПродукт"},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": "КП"},
                                    {"formattedValue": "Счет+Договор"},
                                    {"formattedValue": "Запрос на сроки производства"},
                                ],
                            },
                            {
                                "values": [{"formattedValue": "ЖК Тест", "userEnteredFormat": {"textFormat": {"bold": True}}}],
                            },
                            {
                                "values": [{"formattedValue": "ООО Ромашка"}],
                            },
                            {
                                "values": [
                                    {"formattedValue": "Балконы / ограждения"},
                                    {},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": overdue, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GRAY}},
                                ],
                            },
                            {
                                "values": [
                                    {"formattedValue": "Балконы / ограждения"},
                                    {},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": today_str, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GRAY}},
                                ],
                            },
                            {
                                "values": [
                                    {"formattedValue": "Балконы / ограждения"},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": today_str, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GREEN}},
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService([], grid_response=response))

    result = sheets._get_digest_rows_sync()

    assert len(result["overdue"]) == 1
    assert len(result["today"]) == 1
    assert result["overdue"][0]["object_name"] == "ЖК Тест"
    assert result["overdue"][0]["product_name"] == "Балконы / ограждения"
    assert result["overdue"][0]["step_type"] == "Счет+Договор"


def test_get_digest_rows_accepts_google_rounded_gray(monkeypatch):
    today = datetime.now().date().strftime("%d.%m.%Y")
    rounded_gray = {"red": 0.6, "green": 0.6, "blue": 0.6}
    response = {
        "sheets": [
            {
                "data": [
                    {
                        "rowData": [
                            *[{"values": []} for _ in range(6)],
                            {
                                "values": [
                                    {"formattedValue": "СО\nКонтрагент\nПродукт"},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": "КП"},
                                    {"formattedValue": "Счет+Договор"},
                                ],
                            },
                            {
                                "values": [{"formattedValue": "ЖК Тест", "userEnteredFormat": {"textFormat": {"bold": True}}}],
                            },
                            {
                                "values": [{"formattedValue": "ООО Ромашка"}],
                            },
                            {
                                "values": [
                                    {"formattedValue": "Балконы / ограждения"},
                                    {},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": today, "userEnteredFormat": {"backgroundColor": rounded_gray}},
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService([], grid_response=response))

    result = sheets._get_digest_rows_sync()

    assert len(result["today"]) == 1


def test_get_done_today_rows_uses_green_cells(monkeypatch):
    today = datetime.now().date().strftime("%d.%m.%Y")
    response = {
        "sheets": [
            {
                "data": [
                    {
                        "rowData": [
                            *[{"values": []} for _ in range(6)],
                            {
                                "values": [
                                    {"formattedValue": "СО\nКонтрагент\nПродукт"},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": "КП"},
                                    {"formattedValue": "Счет+Договор"},
                                ],
                            },
                            {
                                "values": [{"formattedValue": "ЖК Тест", "userEnteredFormat": {"textFormat": {"bold": True}}}],
                            },
                            {
                                "values": [{"formattedValue": "ООО Ромашка"}],
                            },
                            {
                                "values": [
                                    {"formattedValue": "Балконы / ограждения"},
                                    {},
                                    {},
                                    {},
                                    {},
                                    {"formattedValue": today, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GREEN}},
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService([], grid_response=response))

    result = sheets._get_done_today_rows_sync()

    assert len(result) == 1
    assert result[0]["step_type"] == "Счет+Договор"
    assert result[0]["status"] == "Готово"
