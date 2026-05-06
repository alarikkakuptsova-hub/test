from pathlib import Path

import pytest
import pytest_asyncio

from bot import db
from bot.handlers import intake
from bot.states import IntakeForm


class DummyState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def get_data(self):
        return dict(self.data)

    async def set_state(self, value):
        self.state = value

    async def clear(self):
        self.data.clear()
        self.state = None


class DummyBot:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent_messages.append((chat_id, text, kwargs))


class DummyMessage:
    def __init__(self):
        self.answers = []
        self.documents = []
        self.from_user = type('User', (), {'id': 1})()
        self.bot = DummyBot()

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def answer_document(self, document, caption=None, **kwargs):
        self.documents.append((document, caption, kwargs))


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_missing_params_flow_sets_waiting_state(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        'extract_params',
        lambda text, product_type=None: _async_value(
            {
                'product_type': intake.llm.PRODUCT_BALCONIES,
                'params': {'длина': '2000'},
                'missing': ['delivery_date'],
                'client_name': 'ООО Ромашка',
                'client_phone': None,
                'object_name': 'ЖК Тест',
                'quantity': 5,
                'delivery_date': None,
                'delivery_city': 'Хабаровск',
            }
        ),
    )

    result = await intake.start_intake_flow(1, 'test', state)

    assert result['status'] == 'need_params'
    assert 'delivery_date' in result['missing']
    assert 'client_phone' not in result['missing']
    assert state.state == IntakeForm.waiting_params


@pytest.mark.asyncio
async def test_unknown_product(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        'extract_params',
        lambda text, product_type=None: _async_value(
            {
                'product_type': None,
                'params': {},
                'missing': [],
                'client_name': None,
                'client_phone': None,
                'object_name': None,
                'quantity': None,
                'delivery_date': None,
            }
        ),
    )

    result = await intake.start_intake_flow(1, 'нестандартный', state)

    assert result['status'] == 'nonstandard'


@pytest.mark.asyncio
async def test_cancel_updates_request_status():
    state = DummyState()
    request_id = await db.create_request(user_id=5, product_type='Ограждения для застеклённых лоджий', status='started')
    await state.update_data(request_id=request_id)

    result = await intake.cancel_flow(state)
    requests = await db.get_requests_for_report(__import__('datetime').date.today(), __import__('datetime').date.today())

    assert result['status'] == 'cancelled_manual'
    assert requests[0]['status'] == 'cancelled_manual'


@pytest.mark.asyncio
async def test_cancel_without_active_request_returns_no_active():
    state = DummyState()

    result = await intake.cancel_flow(state)

    assert result['status'] == 'no_active_request'


@pytest.mark.asyncio
async def test_drawing_without_text_enters_pending_state():
    state = DummyState()

    result = await intake.handle_drawing_without_text(state, 'data/temp/file.png')

    assert result['status'] == 'pending_drawing'
    assert state.state == intake.IntakeForm.waiting_drawing


@pytest.mark.asyncio
async def test_continue_after_collection_requests_defaults_confirmation():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        client_name='ООО Ромашка',
        client_phone='+79990000000',
        object_name='ЖК Тест',
        quantity=5,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        defaults_confirmed=False,
    )

    result = await intake._maybe_continue_after_collection(1, state)

    assert result['status'] == 'confirm_defaults'
    assert 'Высота общая' in result['summary']
    assert state.state == IntakeForm.waiting_defaults_confirm


@pytest.mark.asyncio
async def test_request_order_confirmation_sets_waiting_confirm():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'длина': '2000', 'ширина': '800', 'глубина': '600'},
        client_name='ООО Ромашка',
        client_phone=None,
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)

    assert result['status'] == 'confirm_order'
    assert 'Продукт: Короба кондиционеров' in result['summary']
    assert 'Объект: ЖК Тест' in result['summary']
    assert state.state == IntakeForm.waiting_confirm


@pytest.mark.asyncio
async def test_balcony_length_routing_requires_smoke_passage_params():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '4.5 м'},
        missing=[],
        client_name='ООО Ромашка',
        client_phone=None,
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)
    data = await state.get_data()

    assert result['status'] == 'confirm_order'
    assert data['product_type'] == intake.llm.PRODUCT_SMOKE_PASSAGES
    assert data['params']['длина'] == '4500'
    assert intake.llm.PRODUCT_SMOKE_PASSAGES in result['summary']
    assert 'больше 4000 мм' in result['summary']
    assert state.state == IntakeForm.waiting_confirm


@pytest.mark.asyncio
async def test_balcony_length_routing_preserves_decimal_meters_from_text(monkeypatch):
    state = DummyState()
    text = (
        'Ограждения для застеклённых лоджий. Объект: ЖК Тест. Клиент: ООО Тест. '
        'Количество: 2. Длина: 4,5 м. Желаемая дата поставки: 20.05.2026. '
        'Город поставки: Владивосток.'
    )
    monkeypatch.setattr(
        intake.llm,
        '_call_ollama',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('Ollama should not be called')),
    )

    result = await intake.start_intake_flow(1, text, state)
    data = await state.get_data()

    assert result['status'] == 'confirm_order'
    assert data['product_type'] == intake.llm.PRODUCT_SMOKE_PASSAGES
    assert data['params']['длина'] == '4500'
    assert 'Длина больше 4000 мм' in result['summary']
    assert f'Продукт: {intake.llm.PRODUCT_SMOKE_PASSAGES}' in result['summary']
    assert '- Высота общая: 1250' in result['summary']
    assert '- Цвет: 9005' in result['summary']
    assert '- Количество: 2' in result['summary']


@pytest.mark.asyncio
async def test_answer_missing_param_stores_top_level_fields():
    state = DummyState()
    await state.update_data(missing=['client_phone', 'delivery_date'], params={}, retry_counts={})

    result = await intake.answer_missing_param(state, '+79990000000')

    assert result['status'] == 'need_params'
    assert (await state.get_data())['client_phone'] == '+79990000000'

    result = await intake.answer_missing_param(state, '20.05.2026')

    assert result['status'] == 'ready'
    data = await state.get_data()
    assert data['delivery_date'] == '20.05.2026'


@pytest.mark.asyncio
async def test_answer_missing_param_accepts_grouped_reply():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['client_name', 'object_name', 'delivery_date', 'delivery_city'],
        params={'длина': '2000'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(
        state,
        'Объект: ЖК Тест. Клиент: ООО Ромашка. Желаемая дата поставки: 20.05.2026. Город поставки: Хабаровск.'
    )

    assert result['status'] == 'ready'
    data = await state.get_data()
    assert data['object_name'] == 'ЖК Тест'
    assert data['client_name'] == 'ООО Ромашка'
    assert data['delivery_date'] == '20.05.2026'
    assert data['delivery_city'] == 'Хабаровск'


@pytest.mark.asyncio
async def test_answer_missing_param_accepts_contextual_city_reply():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['delivery_date', 'delivery_city'],
        params={'длина': '2000'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, 'Город Иркутск')

    assert result['status'] == 'need_params'
    data = await state.get_data()
    assert data['delivery_city'] == 'Иркутск'
    assert data['missing'] == ['delivery_date']


@pytest.mark.asyncio
async def test_answer_missing_param_accepts_contextual_date_reply():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['delivery_date', 'delivery_city'],
        params={'длина': '2000'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, '20.05.2026')

    assert result['status'] == 'need_params'
    data = await state.get_data()
    assert data['delivery_date'] == '20.05.2026'
    assert data['missing'] == ['delivery_city']


def test_render_order_summary_includes_common_fields_and_params():
    summary = intake._render_order_summary(
        {
            'product_type': intake.llm.PRODUCT_BALCONIES,
            'object_name': 'ЖК Тест',
            'client_name': 'ООО Ромашка',
            'client_phone': None,
            'quantity': 5,
            'delivery_date': '20.05.2026',
            'delivery_city': 'Хабаровск',
            'params': {'длина': '2000'},
        }
    )

    assert 'Продукт: Ограждения для застеклённых лоджий' in summary
    assert 'Телефон: не указан' in summary
    assert 'Город поставки: Хабаровск' in summary
    assert '- Длина: 2000' in summary


@pytest.mark.asyncio
async def test_answer_missing_param_rejects_invalid_delivery_date():
    state = DummyState()
    await state.update_data(missing=['delivery_date'], params={}, retry_counts={})

    result = await intake.answer_missing_param(state, 'tomorrow')

    assert result['status'] == 'invalid_date'


def test_render_missing_prompt_groups_multiple_questions():
    prompt = intake._render_missing_prompt(['client_name', 'object_name', 'delivery_date', 'delivery_city'])

    assert 'Нужно уточнить несколько данных' in prompt
    assert '- Клиент' in prompt
    assert '- Объект' in prompt
    assert '- Желаемая дата поставки' in prompt
    assert '- Город поставки' in prompt
    assert 'Клиент: ООО Пример' in prompt
    assert '\nОбъект: ЖК Пример\n' in prompt


@pytest.mark.asyncio
async def test_partial_failure_offers_retry(monkeypatch):
    state = DummyState()
    await state.update_data(
        request_id=1,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        client_name='ООО Ромашка',
        client_phone='+79990000000',
        object_name='ЖК Тест',
        quantity=1,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        defaults_confirmed=True,
        drawing_path=None,
    )
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: _async_value(None))
    monkeypatch.setattr(intake.contacts, 'create_contact', lambda name, phone: _async_value(9))

    async def fail_excel(*args, **kwargs):
        raise RuntimeError('excel down')

    monkeypatch.setattr(intake.excel, 'fill_and_export', fail_excel)

    result = await intake.continue_after_params(5, state)

    assert result['status'] == 'error'
    assert result['error_type'] == 'excel'
    assert result['retry_action'] == intake.RETRY_BUTTON_TEXT


def test_build_excel_params_for_balconies_applies_defaults_and_quantity():
    params = intake._build_excel_params(
        {
            'product_type': intake.llm.PRODUCT_BALCONIES,
            'params': {'длина': '2000'},
            'quantity': 5,
        }
    )

    assert params == {
        'длина': '2000',
        'высота_общая': intake.BALCONY_DEFAULT_HEIGHT,
        'цвет': intake.BALCONY_DEFAULT_COLOR,
        'количество': '5',
    }


def test_build_offer_pdf_path_uses_object_name_and_today(monkeypatch):
    class FakeDate:
        @classmethod
        def today(cls):
            from datetime import datetime
            return datetime.strptime('06.05.2026', '%d.%m.%Y').date()

    monkeypatch.setattr(intake, 'date', FakeDate)

    path = intake._build_offer_pdf_path({'object_name': 'ЖК Тест/1'}, 15)

    assert 'Коммерческое предложение ЖК Тест_1 06.05.2026.pdf' in path


@pytest.mark.asyncio
async def test_completed_response_sends_pdf_when_file_exists():
    message = DummyMessage()
    pdf_path = Path.cwd() / 'data' / 'temp' / 'test-intake-offer.pdf'
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b'%PDF-1.4 test')
    try:
        await intake._send_intake_response(
            message,
            {
                'status': 'completed',
                'pdf_path': str(pdf_path),
                'row': 112,
                'yougile_task_id': 'task-123',
                'yougile_offer_url': 'https://example.test/kp.pdf',
            },
        )

        assert len(message.documents) == 1
        assert 'КП' in message.documents[0][1]
        assert 'CRM' in message.documents[0][1]
        assert 'менеджеру' in message.documents[0][1]
        assert message.answers == []
    finally:
        if pdf_path.exists():
            pdf_path.unlink()


@pytest.mark.asyncio
async def test_completed_response_falls_back_to_text_when_pdf_missing():
    message = DummyMessage()
    missing_path = Path('missing-offer.pdf')

    await intake._send_intake_response(
        message,
        {'status': 'completed', 'pdf_path': str(missing_path)},
    )

    assert len(message.documents) == 0
    assert len(message.answers) == 1


@pytest.mark.asyncio
async def test_nonstandard_response_notifies_admin():
    message = DummyMessage()

    await intake._send_intake_response(
        message,
        {
            'status': 'nonstandard',
            'request_id': 55,
            'source_text': 'Нужно что-то нестандартное',
        },
    )

    assert len(message.answers) == 1
    assert len(message.bot.sent_messages) == 1
    assert 'Нестандартная заявка требует внимания' in message.bot.sent_messages[0][1]


async def _async_value(value):
    return value
