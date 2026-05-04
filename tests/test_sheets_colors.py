from datetime import datetime, timedelta

from bot.services import sheets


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


class DummySpreadsheetsApi:
    def __init__(self, sink, get_response=None):
        self.sink = sink
        self.get_response = get_response or {}

    def values(self):
        return DummyValuesApi(self.sink)

    def batchUpdate(self, **kwargs):
        return DummyExecutable({}, self.sink, ("batchUpdate", kwargs))

    def get(self, **kwargs):
        return DummyExecutable(self.get_response, self.sink, ("get", kwargs))


class DummyService:
    def __init__(self, sink, get_response=None):
        self.api = DummySpreadsheetsApi(sink, get_response)

    def spreadsheets(self):
        return self.api


def test_color_white():
    assert sheets.COLOR_WHITE == {"red": 1, "green": 1, "blue": 1}


def test_color_gray():
    assert sheets.COLOR_GRAY == {"red": 0.85, "green": 0.85, "blue": 0.85}


def test_color_green():
    assert sheets.COLOR_GREEN == {"red": 0.56, "green": 0.93, "blue": 0.56}


def test_write_kp_date_uses_user_entered_format(monkeypatch):
    calls = []
    sheet_meta = {"sheets": [{"properties": {"title": sheets.SHEET_NAME, "sheetId": 355444694}}]}
    monkeypatch.setattr(sheets, "_sheet_id", None)
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService(calls, sheet_meta))

    row = sheets._write_kp_date_sync("ООО Ромашка", "Балконы / ограждения")

    assert row == 7
    batch_call = [item for item in calls if item[0] == "batchUpdate"][0]
    color = batch_call[1]["body"]["requests"][0]["repeatCell"]["cell"]["userEnteredFormat"]["backgroundColor"]
    assert color == sheets.COLOR_WHITE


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
                            {"values": []},
                            {
                                "values": [{}, {}, {}, {}, {}, {"formattedValue": overdue, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GRAY}}],
                            },
                            {
                                "values": [{}, {}, {}, {}, {}, {"formattedValue": today_str, "userEnteredFormat": {"backgroundColor": sheets.COLOR_GRAY}}],
                            },
                            {
                                "values": [{}, {}, {}, {}, {}, {}, {}, {}],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    monkeypatch.setattr(sheets, "get_service", lambda: DummyService([], response))

    result = sheets._get_digest_rows_sync()

    assert len(result["overdue"]) == 1
    assert len(result["today"]) == 1
    assert len(result["no_plan"]) == 1
