import pytest

from bot.handlers import digest


class DummyBot:
    def __init__(self):
        self.messages = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.messages.append((chat_id, text, reply_markup))


class DummyState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def set_state(self, state):
        self.state = state

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def get_data(self):
        return dict(self.data)

    async def clear(self):
        self.data.clear()
        self.state = None


class DummyUser:
    def __init__(self, user_id):
        self.id = user_id


class DummyMessage:
    def __init__(self, user_id=1):
        self.answers = []
        self.from_user = DummyUser(user_id)
        self.bot = DummyBot()

    async def answer(self, text, reply_markup=None):
        self.answers.append((text, reply_markup))


@pytest.mark.asyncio
async def test_done_callback_marks_green(monkeypatch):
    calls = []

    async def fake_mark_done(row, col):
        calls.append((row, col))

    monkeypatch.setattr(digest.sheets, "mark_done", fake_mark_done)

    result = await digest.handle_done_callback(5, 6)

    assert result == {"row": 5, "col": 6}
    assert calls == [(5, 6)]


@pytest.mark.asyncio
async def test_reschedule_callback_persists_row_and_col():
    state = DummyState()

    result = await digest.handle_reschedule_callback(state, 4, 7)

    assert result == {"row": 4, "col": 7}
    assert state.data["row"] == 4
    assert state.data["col"] == 7


@pytest.mark.asyncio
async def test_assign_callback_maps_step_to_sheet_column():
    state = DummyState()
    await digest.handle_assign_callback(state, 10)

    result = await digest.handle_assign_step(state, "Монтаж")

    assert result == {"col": digest.STEP_COLUMN_MAP["Монтаж"]}
    assert state.data["col"] == digest.STEP_COLUMN_MAP["Монтаж"]


@pytest.mark.asyncio
async def test_send_morning_digest_empty(monkeypatch):
    bot = DummyBot()

    async def fake_rows():
        return {"overdue": [], "today": [], "no_plan": []}

    monkeypatch.setattr(digest.sheets, "get_digest_rows", fake_rows)

    await digest.send_morning_digest(bot)

    assert bot.messages[0][1] == "Нет элементов для дайджеста"


def test_render_digest_text_uses_object_product_and_step():
    text = digest._render_digest_text(
        {
            "overdue": [
                {
                    "row": 42,
                    "object_name": "ЖК Скворечник",
                    "product_name": "Балконные ограждения",
                    "step_type": "Счет+Договор",
                    "date": "02.05.2026",
                }
            ],
            "today": [],
            "no_plan": [],
        }
    )

    assert "строка 42" not in text
    assert "ЖК Скворечник — Балконные ограждения — Счет+Договор (02.05.2026)" in text


@pytest.mark.asyncio
async def test_digest_command_sends_to_work_group(monkeypatch):
    message = DummyMessage(user_id=digest.config.ADMIN_TELEGRAM_ID)

    async def fake_send(bot):
        await bot.send_message(digest.config.DIGEST_CHAT_ID, "digest")

    monkeypatch.setattr(digest, "send_morning_digest", fake_send)

    result = await digest.on_digest_command(message)

    assert result == {"status": "sent"}
    assert message.bot.messages[0][0] == digest.config.DIGEST_CHAT_ID
    assert message.answers[-1][0] == "✅ Дайджест отправлен в рабочую группу."
