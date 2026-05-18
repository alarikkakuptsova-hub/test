import asyncio
from pathlib import Path

import pytest
import pytest_asyncio

from bot import db
from bot.handlers import intake
from bot.products.fixtures import build_product_intake_fixtures
from bot.products import registry
from bot.states import IntakeForm
from tests._intake_harness.bot_session import (
    DummyBot,
    DummyState,
    FakeCallback as DummyCallback,
    FakeMessage as DummyMessage,
)


def _write_valid_pdf(path: Path, text: str = "test offer") -> None:
    if intake.drawing_selector.fitz is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4 renderer-unavailable-fallback")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = intake.drawing_selector.fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        doc.save(path)
    finally:
        doc.close()


def _write_png(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (24, 24)) -> None:
    try:
        from PIL import Image
    except Exception:
        pytest.skip("Pillow is unavailable")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def _fake_fitz_for_page_image(page_image):
    class FakePixmap:
        width = page_image.width
        height = page_image.height
        samples = page_image.convert("RGB").tobytes()

    class FakePage:
        def insert_text(self, *args, **kwargs):
            return None

        def get_pixmap(self, *args, **kwargs):
            return FakePixmap()

    class FakeDoc:
        page_count = 1

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def load_page(self, index):
            return FakePage()

        def new_page(self):
            return FakePage()

        def save(self, path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b"%PDF-1.4 fake-rendered")

        def close(self):
            return None

    class FakeFitz:
        class Matrix:
            def __init__(self, *_args):
                pass

        @staticmethod
        def open(_path):
            return FakeDoc()

    return FakeFitz


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_policy_table_invalid_format_field_added_to_missing(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        'extract_params',
        lambda text, product_type=None: _async_value(
            {
                'product_type': intake.llm.PRODUCT_BALCONIES,
                'params': {'длина': '2000'},
                'missing': [],
                'client_name': 'ООО Ромашка',
                'client_phone': None,
                'object_name': 'ЖК Тест',
                'quantity': 5,
                'delivery_date': '32.13.2026',
                'delivery_city': 'Хабаровск',
                'extracted_fields': {
                    'delivery_date': intake.llm.ExtractedField(
                        value='32.13.2026', source='regex', validated=False, reason='invalid_format'
                    ),
                },
            }
        ),
    )

    result = await intake.start_intake_flow(1, 'test', state)

    assert result['status'] == 'need_params'
    assert 'delivery_date' in result['missing']


@pytest.mark.asyncio
async def test_policy_table_llm_critical_field_marked_in_state(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        'extract_params',
        lambda text, product_type=None: _async_value(
            {
                'product_type': intake.llm.PRODUCT_BALCONIES,
                'params': {'длина': '2000'},
                'missing': [],
                'client_name': 'ООО Авто',
                'client_phone': None,
                'object_name': 'ЖК Тест',
                'quantity': 5,
                'delivery_date': '20.05.2026',
                'delivery_city': 'Хабаровск',
                'extracted_fields': {
                    'client_name': intake.llm.ExtractedField(
                        value='ООО Авто', source='llm', validated=True
                    ),
                },
            }
        ),
    )

    await intake.start_intake_flow(1, 'test', state)

    assert 'client_name' in state.data.get('llm_critical_fields', [])
    assert 'client_name' not in state.data.get('missing', [])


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

    assert result['status'] == 'choose_product'
    assert result['source_text'] == 'нестандартный'
    assert state.state == IntakeForm.waiting_product_type
    assert state.data['pending_product_text'] == 'нестандартный'


@pytest.mark.asyncio
async def test_product_choice_reparses_pending_text_with_selected_product(monkeypatch):
    state = DummyState()
    message = DummyMessage(user_id=9)
    request_id = await db.create_request(user_id=9)
    await state.update_data(
        request_id=request_id,
        pending_product_text='Кол во корзины 240шт на один дом\n570*630*900',
    )
    calls = []

    async def fake_extract(text, product_type=None):
        calls.append((text, product_type))
        return {
            'product_type': product_type,
            'params': {'ширина': '570', 'высота': '630', 'глубина': '900'},
            'missing': [],
            'client_name': None,
            'client_phone': None,
            'object_name': 'Дом Валентинка',
            'quantity': 240,
            'delivery_date': None,
            'delivery_city': None,
        }

    monkeypatch.setattr(intake.llm, 'extract_params', fake_extract)
    monkeypatch.setattr(intake, '_llm_processing_text', lambda: 'думаю до 5 мин')

    callback = DummyCallback(
        'select_product:ac_boxes',
        message=message,
        user_id=9,
    )

    await intake.on_select_product(callback, state)

    assert callback.answers == [('Выбрано: продукт — Короба кондиционеров', {})]
    assert calls == [
        (
            'Кол во корзины 240шт на один дом\n570*630*900',
            intake.llm.PRODUCT_AC_BOXES,
        )
    ]
    assert message.answers[0][0] == 'думаю до 5 мин'
    assert len(message.photos) == 1
    assert intake.AC_BOX_DEFAULT_VARIANT_NOTICE in message.photos[0][1]
    assert 'Уточните пожалуйста несколько данных для расчёта:' in message.photos[0][1]
    assert state.state == IntakeForm.waiting_params
    assert state.data['params'] == {
        'ширина': '570',
        'высота': '630',
        'глубина': '900',
        'тип_короба': 'with_extension',
    }
    assert state.data['quantity'] == 240


def test_product_choice_text_resolves_product_alias_without_risky_basket_guess():
    assert intake._resolve_product_choice_text('это короба кондиционеров').product_id == 'ac_boxes'
    assert intake._resolve_product_choice_text('защитный короб для кондиционера').product_id == 'ac_boxes'
    assert intake._resolve_product_choice_text('короб для внешнего блока кондиционера').product_id == 'ac_boxes'
    assert intake._resolve_product_choice_text('балконы').product_id == 'balconies'
    assert intake._resolve_product_choice_text('корзины') is None
    assert intake._resolve_product_choice_text('корзина для кондиционера') is None


@pytest.mark.asyncio
async def test_product_choice_accepts_text_instead_of_button(monkeypatch):
    state = DummyState()
    message = DummyMessage(user_id=9, text='это короба кондиционеров')
    request_id = await db.create_request(user_id=9)
    await state.update_data(
        request_id=request_id,
        pending_product_text='Кол во корзины 240шт на один дом\n570*630*900',
    )
    calls = []

    async def fake_continue(manager_id, state, product, message):
        calls.append((manager_id, product.product_id, message.text))

    monkeypatch.setattr(intake, '_continue_after_product_choice', fake_continue)

    await intake.on_waiting_product_type_text(message, state)

    assert calls == [(9, 'ac_boxes', 'это короба кондиционеров')]
    assert message.answers == []


@pytest.mark.asyncio
async def test_product_choice_unknown_text_keeps_buttons():
    state = DummyState()
    message = DummyMessage(user_id=9, text='корзины')

    await intake.on_waiting_product_type_text(message, state)

    assert len(message.answers) == 1
    assert 'Не понял продукт' in message.answers[0][0]
    assert message.answers[0][1].get('reply_markup') is not None


@pytest.mark.asyncio
async def test_cancel_updates_request_status():
    state = DummyState()
    request_id = await db.create_request(user_id=5, product_type='Ограждения для застеклённых лоджий', status='started')
    await db.save_request_draft(request_id, 5, 'Ограждения для застеклённых лоджий', {}, {}, status='draft')
    await state.update_data(request_id=request_id)

    result = await intake.cancel_flow(state)
    requests = await db.get_requests_for_report(__import__('datetime').date.today(), __import__('datetime').date.today())
    draft = await db.get_request_draft(request_id)

    assert result['status'] == 'cancelled_manual'
    assert requests[0]['status'] == 'cancelled_manual'
    assert draft is not None
    assert draft['status'] == 'cancelled'


@pytest.mark.asyncio
async def test_cancel_without_active_request_returns_no_active():
    state = DummyState()

    result = await intake.cancel_flow(state)

    assert result['status'] == 'no_active_request'


@pytest.mark.asyncio
async def test_processing_notification_has_cancel_button():
    message = DummyMessage()

    await intake._make_notify(message)()

    assert message.answers[0][0] == intake.CALCULATING_TEXT
    keyboard = message.answers[0][1]['reply_markup']
    button = keyboard.inline_keyboard[0][0]
    assert button.text == intake.CANCEL_PROCESSING_TEXT
    assert button.callback_data == 'cancel_processing'


@pytest.mark.asyncio
async def test_cancel_processing_callback_clears_active_request():
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    await state.update_data(request_id=request_id)
    message = DummyMessage(user_id=5)
    callback = DummyCallback('cancel_processing', message=message, user_id=5)

    await intake.on_cancel_processing(callback, state)
    request = await db.get_request(request_id)

    assert request['status'] == 'cancelled_manual'
    assert state.data == {}
    assert 'Заявка отменена' in message.answers[0][0]
    assert callback.answers == [('Отменено', {})]


@pytest.mark.asyncio
async def test_continue_after_params_stops_when_cancelled_during_processing(monkeypatch):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    await state.update_data(
        request_id=request_id,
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
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )
    excel_calls = []

    async def fake_contact(*args):
        await intake.cancel_flow(state)
        return 9

    async def fake_excel(*args):
        excel_calls.append(args)

    monkeypatch.setattr(intake, '_get_or_create_contact_id', fake_contact)
    monkeypatch.setattr(intake.excel, 'fill_and_export', fake_excel)

    result = await intake.continue_after_params(5, state)
    request = await db.get_request(request_id)

    assert result == {'status': 'cancelled_manual', 'request_id': request_id}
    assert request['status'] == 'cancelled_manual'
    assert excel_calls == []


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
        object_name='ЖК Acceptance Missing Pdf',
        quantity=5,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        defaults_confirmed=False,
    )

    result = await intake._maybe_continue_after_collection(1, state)

    assert result['status'] == 'confirm_defaults'
    assert 'Высота общая' in result['summary']
    assert 'Длина ограждения: 2000' in result['summary']
    assert 'Значения по умолчанию:' in result['summary']
    assert '- Цвет: RAL 9005' in result['summary']
    assert state.state == IntakeForm.waiting_defaults_confirm


@pytest.mark.asyncio
async def test_request_order_confirmation_sets_waiting_confirm():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': 'графит',
            'тип_короба': 'без удлинителя',
            'толщина_кассеты': '0.8',
        },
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
    assert 'Тип: Без удлинителя' in result['summary']
    assert '900×600×550 мм, RAL 7024, 2 шт, Без удлинителя, кассета металл 0.8 мм' in result['summary']
    assert 'Объект: ЖК Тест' in result['summary']
    assert state.state == IntakeForm.waiting_confirm


@pytest.mark.asyncio
async def test_ac_boxes_missing_defaults_variant_to_extension_and_notifies_manager():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'ширина': '900', 'высота': '600', 'глубина': '550'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert result['missing'] == ['цвет', 'толщина_фасада', 'толщина_кассеты']
    assert result['notice'] == intake.AC_BOX_DEFAULT_VARIANT_NOTICE
    assert result['allow_without_extension_switch'] is True
    assert data['params']['тип_короба'] == 'with_extension'
    assert data['ac_box_variant_defaulted'] is True
    assert state.state == IntakeForm.waiting_params


@pytest.mark.asyncio
async def test_ac_boxes_default_variant_notice_is_sent_with_html(monkeypatch, tmp_path):
    illustration = tmp_path / 'ac-box.png'
    _write_png(illustration, (80, 80, 80))
    monkeypatch.setattr(intake.intake_rules, 'AC_BOX_ILLUSTRATION', illustration)
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'ширина': '900', 'высота': '600', 'глубина': '550', 'цвет': 'графит'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)
    message = DummyMessage()
    await intake._send_intake_response(message, result)

    assert len(message.photos) == 1
    assert intake.AC_BOX_DEFAULT_VARIANT_NOTICE in message.photos[0][1]
    assert message.photos[0][2]['parse_mode'] == 'HTML'
    keyboard = message.photos[0][2]['reply_markup']
    assert keyboard is not None
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    assert any(button.text == 'Оставить 0,8 мм' for button in buttons)
    assert any(button.text == 'Без удлинителя' for button in buttons)


@pytest.mark.asyncio
async def test_ac_boxes_missing_prompt_without_extension_button_accepts_variant():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': 'графит',
            'тип_короба': 'with_extension',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )
    await state.set_state(IntakeForm.waiting_params)
    message = DummyMessage()

    await intake.on_ac_box_variant(DummyCallback('ac_box_variant_without_extension', message=message), state)
    data = await state.get_data()

    assert data['params']['тип_короба'] == 'without_extension'
    assert data['missing'] == ['толщина_кассеты']
    response_text = (message.photos[-1][1] if message.photos else message.answers[-1][0])
    assert 'Толщина фасада' not in response_text


@pytest.mark.asyncio
async def test_ac_box_without_extension_switch_survives_cassette_choice():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': 'графит',
            'тип_короба': 'with_extension',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        ac_box_variant_defaulted=True,
        missing_illustration_sent=True,
    )
    await state.set_state(IntakeForm.waiting_params)
    message = DummyMessage()

    await intake.on_ac_box_cassette_thickness(
        DummyCallback('ac_box_cassette_thickness_default', message=message), state
    )

    keyboard = message.answers[-1][1]['reply_markup']
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    assert any(button.text == 'Без удлинителя' for button in buttons)


@pytest.mark.asyncio
async def test_ac_boxes_initial_missing_prompt_shows_without_extension_button(monkeypatch, tmp_path):
    illustration = tmp_path / 'ac-box.png'
    _write_png(illustration, (80, 80, 80))
    monkeypatch.setattr(intake.intake_rules, 'AC_BOX_ILLUSTRATION', illustration)
    state = DummyState()
    message = DummyMessage()

    result = await intake._store_extracted_intake_result(
        state,
        request_id=1,
        extracted={
            'product_type': intake.llm.PRODUCT_AC_BOXES,
            'params': {'ширина': '900', 'высота': '600', 'глубина': '550', 'цвет': 'графит'},
            'missing': [],
            'client_name': 'ООО Ромашка',
            'client_phone': None,
            'object_name': 'ЖК Тест',
            'quantity': 2,
            'delivery_date': None,
            'delivery_city': 'Хабаровск',
        },
    )
    await intake._send_intake_response(message, result)

    assert result['allow_without_extension_switch'] is True
    keyboard = message.photos[0][2]['reply_markup']
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    assert any(button.text == 'Без удлинителя' for button in buttons)


@pytest.mark.asyncio
async def test_ac_boxes_ordered_dimensions_answer_fills_width_height_depth():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'_dimensions_order_unconfirmed': True, 'тип_короба': 'with_extension'},
        missing=['размеры_короба', 'толщина_фасада'],
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake.answer_missing_param(state, '570, 650, 900')
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert result['missing'] == ['толщина_фасада']
    assert data['params']['ширина'] == '570'
    assert data['params']['высота'] == '650'
    assert data['params']['глубина'] == '900'
    assert '_dimensions_order_unconfirmed' not in data['params']


@pytest.mark.parametrize('answer', ['900, 600, 450', '900\n600\n450', '900 600 450'])
@pytest.mark.asyncio
async def test_ac_boxes_sequential_numbers_fill_fresh_dimension_fields(answer):
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'тип_короба': 'with_extension'},
        missing=['quantity', 'ширина', 'высота', 'глубина', 'цвет', 'толщина_фасада'],
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake.answer_missing_param(state, answer)
    data = await state.get_data()

    assert data['params']['ширина'] == '900'
    assert data['params']['высота'] == '600'
    assert data['params']['глубина'] == '450'
    assert 'ширина' not in result['missing']
    assert 'высота' not in result['missing']
    assert 'глубина' not in result['missing']
    assert result.get('batch_retry') is not True


@pytest.mark.asyncio
async def test_ac_boxes_grouped_reply_accepts_sequential_dimension_line():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'тип_короба': 'with_extension'},
        missing=['quantity', 'ширина', 'высота', 'глубина', 'цвет', 'толщина_фасада'],
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake.answer_missing_param(
        state,
        'Количество: 2\n900 600 450\nЦвет: графит\nТолщина фасада: 300',
    )
    data = await state.get_data()

    assert result['status'] == 'ready'
    assert result['missing'] == []
    assert data['quantity'] == 2
    assert data['params']['ширина'] == '900'
    assert data['params']['высота'] == '600'
    assert data['params']['глубина'] == '450'
    assert data['params']['цвет'] == '7024'
    assert data['params']['толщина_фасада'] == '300'


@pytest.mark.asyncio
async def test_ac_boxes_with_extension_requires_facade_thickness():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': 'белый',
            'тип_короба': 'с удлинителем',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)

    assert result['status'] == 'need_params'
    assert result['missing'] == ['толщина_фасада', 'толщина_кассеты']


def test_build_excel_params_creates_ac_box_position():
    params = intake._build_excel_params(
        {
            'product_type': intake.llm.PRODUCT_AC_BOXES,
            'params': {
                'ширина': '900',
                'высота': '600',
                'глубина': '550',
                'цвет': 'шоколад',
                'тип_короба': 'без удлинителя',
                'толщина_кассеты': '0.8',
            },
            'quantity': 20,
        }
    )

    assert params['количество'] == '20'
    assert params['positions'] == [
        {
            'variant': 'without_extension',
            'width': '900',
            'height': '600',
            'depth': '550',
            'color': '8017',
                'quantity': '20',
                'facade_thickness': None,
                'cassette_thickness': '0.8',
        }
    ]


@pytest.mark.asyncio
async def test_confirm_send_asks_for_drawing_before_external_steps(monkeypatch):
    state = DummyState()
    await state.update_data(
        request_id=1,
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        dry_run=False,
    )
    monkeypatch.setattr(
        intake,
        'continue_after_params',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('external steps should wait for drawing decision')),
    )

    result = await intake._maybe_continue_after_collection(5, state)

    assert result == {'status': 'ask_drawing'}
    assert state.state == IntakeForm.waiting_drawing_decision


@pytest.mark.asyncio
async def test_defaults_keep_asks_for_drawing_before_external_steps(monkeypatch):
    state = DummyState()
    message = DummyMessage()
    callback = DummyCallback('defaults_keep', message=message, user_id=5)
    await state.update_data(
        request_id=1,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '3000'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        dry_run=False,
    )
    monkeypatch.setattr(
        intake,
        'continue_after_params',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('external steps should wait for drawing decision')),
    )

    await intake.on_defaults_keep(callback, state)
    data = await state.get_data()

    assert data['defaults_confirmed'] is True
    assert data['params']['высота_общая'] == intake.BALCONY_DEFAULT_HEIGHT
    assert state.state == IntakeForm.waiting_drawing_decision
    assert message.answers[-1][0] == 'Есть чертёж для этой заявки?'


@pytest.mark.asyncio
async def test_default_color_change_asks_for_drawing_before_external_steps(monkeypatch):
    state = DummyState()
    message = DummyMessage(user_id=5, text='RAL 9006')
    await state.update_data(
        request_id=1,
        product_type=intake.llm.PRODUCT_SMOKE_PASSAGES,
        params={'длина': '242000', 'высота_общая': '1030'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        dry_run=False,
    )
    monkeypatch.setattr(
        intake,
        'continue_after_params',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('external steps should wait for drawing decision')),
    )

    await intake.on_default_color(message, state)
    data = await state.get_data()

    assert data['defaults_confirmed'] is True
    assert data['params']['цвет'] == '9006'
    assert state.state == IntakeForm.waiting_drawing_decision
    assert message.answers[-1][0] == 'Есть чертёж для этой заявки?'


@pytest.mark.asyncio
async def test_confirm_send_answers_callback_before_long_steps(monkeypatch):
    state = DummyState()
    message = DummyMessage()
    callback = DummyCallback('confirm_send', message=message, user_id=5)

    async def fake_maybe_continue(user_id, current_state, notify=None):
        assert callback.answers == [('Запускаю расчёт', {})]
        return {'status': 'ask_drawing'}

    monkeypatch.setattr(intake, '_maybe_continue_after_collection', fake_maybe_continue)

    await intake.on_confirm_send(callback, state)

    assert callback.answers == [('Запускаю расчёт', {})]
    assert message.answers[-1][0] == 'Есть чертёж для этой заявки?'


@pytest.mark.asyncio
async def test_drawing_no_answers_callback_before_long_steps(monkeypatch):
    state = DummyState()
    message = DummyMessage()
    callback = DummyCallback('drawing_no', message=message, user_id=5)

    async def fake_continue(user_id, current_state, notify=None):
        assert callback.answers == [('Продолжаю без чертежа', {})]
        return {'status': 'completed', 'request_id': 1}

    monkeypatch.setattr(intake, 'continue_after_params', fake_continue)

    await intake.on_drawing_no(callback, state)

    assert callback.answers == [('Продолжаю без чертежа', {})]


@pytest.mark.asyncio
async def test_ac_box_variant_button_fills_type_and_reaches_confirmation():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'ширина': '900', 'высота': '600', 'глубина': '550', 'цвет': 'графит', 'толщина_кассеты': '0.8'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )
    callback = DummyCallback('ac_box_variant_without_extension', message=message)

    await intake.on_ac_box_variant(callback, state)
    data = await state.get_data()

    assert data['params']['тип_короба'] == 'without_extension'
    assert state.state == IntakeForm.waiting_confirm
    assert message.photos[-1][1].startswith('Проверьте данные перед расчётом:')
    assert callback.answers == [('Выбрано: Тип короба — Без удлинителя', {})]


@pytest.mark.asyncio
async def test_flexible_bordure_button_ack_names_selection_and_summary_is_russian():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_FLEXIBLE_BORDERS,
        params={'длина': '2000', 'высота': '120', 'толщина_профиля': '1.2'},
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=10,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )
    callback = DummyCallback('flex_bordure_variant_t', message=message)

    await intake.on_flex_bordure_variant(callback, state)
    data = await state.get_data()
    summary = message.answers[-1][0]

    assert data['params']['тип_бордюра'] == 't_bordure'
    assert callback.answers == [('Выбрано: Тип бордюра — T-бордюр', {})]
    assert '- Тип бордюра: T-бордюр' in summary
    assert 't_bordure' not in summary


@pytest.mark.asyncio
async def test_ac_boxes_positions_reach_confirmation_without_top_level_quantity():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'positions': [
                {
                    'width': '900',
                    'height': '600',
                    'depth': '550',
                    'color': '7024',
                    'quantity': '10',
                    'variant': 'without_extension',
                    'cassette_thickness': '0.8',
                },
                {
                    'width': '1000',
                    'height': '700',
                    'depth': '600',
                    'color': '9003',
                    'quantity': '5',
                    'variant': 'without_extension',
                    'cassette_thickness': '0.8',
                },
            ]
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)

    assert result['status'] == 'confirm_order'
    assert 'Короб 1: 900×600×550 мм, RAL 7024, 10 шт' in result['summary']
    assert 'Короб 2: 1000×700×600 мм, RAL 9003, 5 шт' in result['summary']


@pytest.mark.asyncio
async def test_ac_boxes_confirmation_sends_size_illustration(monkeypatch, tmp_path):
    illustration = tmp_path / 'ac-box.png'
    _write_png(illustration, (80, 80, 80))
    monkeypatch.setattr(intake.intake_rules, 'AC_BOX_ILLUSTRATION', illustration)
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        quantity=10,
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)
    message = DummyMessage()
    await intake._send_intake_response(message, result)

    assert result['illustration_path'] == str(illustration)
    assert len(message.photos) == 1
    assert message.answers == []


@pytest.mark.asyncio
async def test_ac_boxes_more_than_three_positions_requires_new_calculation():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'positions': [
                {
                    'width': str(900 + index),
                    'height': '600',
                    'depth': '550',
                    'color': '7024',
                    'quantity': '1',
                    'variant': 'without_extension',
                    'cassette_thickness': '0.8',
                }
                for index in range(4)
            ]
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)

    assert result == {'status': 'too_many_ac_box_positions'}
    assert state.state == IntakeForm.waiting_params


@pytest.mark.asyncio
async def test_ac_boxes_more_than_three_colors_same_size_can_confirm():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'positions': [
                {
                    'width': '900',
                    'height': '600',
                    'depth': '550',
                    'color': color,
                    'quantity': '1',
                    'variant': 'without_extension',
                    'cassette_thickness': '0.8',
                }
                for color in ('7024', '9003', '8017', '9005')
            ]
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    result = await intake._request_order_confirmation(state)

    assert result['status'] == 'confirm_order'
    assert state.state == IntakeForm.waiting_confirm


@pytest.mark.asyncio
async def test_confirm_edit_shows_field_menu_without_clearing_state():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )
    callback = DummyCallback('confirm_edit', message=message)

    await intake.on_confirm_edit(callback, state)
    data = await state.get_data()

    assert data['object_name'] == 'ЖК Тест'
    assert 'Что изменить?' in message.answers[-1][0]
    keyboard = message.answers[-1][1]['reply_markup']
    callback_ids = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert 'edit_field:object_name' in callback_ids
    assert 'edit_field:цвет' in callback_ids


@pytest.mark.asyncio
async def test_balcony_edit_menu_includes_default_height_and_color():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '242000'},
        client_name='ООО Хамада',
        object_name='ЖК Басаргина',
        quantity=1,
        delivery_date='05.11.2026',
        delivery_city='Владивосток',
    )

    await intake.on_confirm_edit(DummyCallback('confirm_edit', message=message), state)

    text = message.answers[-1][0]
    assert '- Высота общая: 1250 мм' in text
    assert '- Цвет: RAL 9005' in text
    keyboard = message.answers[-1][1]['reply_markup']
    callback_ids = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert 'edit_field:высота_общая' in callback_ids


@pytest.mark.asyncio
async def test_smoke_passage_edit_menu_includes_default_height_and_color_after_routing():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_SMOKE_PASSAGES,
        params={'длина': '242000'},
        client_name='ООО Хамада',
        object_name='ЖК Басаргина',
        quantity=1,
        delivery_date='05.11.2026',
        delivery_city='Владивосток',
    )

    await intake.on_confirm_edit(DummyCallback('confirm_edit', message=message), state)

    text = message.answers[-1][0]
    assert '- Высота общая: 1250 мм' in text
    assert '- Цвет: RAL 9005' in text
    keyboard = message.answers[-1][1]['reply_markup']
    callback_ids = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert 'edit_field:высота_общая' in callback_ids
    assert 'edit_field:цвет' in callback_ids


@pytest.mark.asyncio
async def test_edit_balcony_height_updates_summary():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '242000'},
        client_name='ООО Хамада',
        object_name='ЖК Басаргина',
        quantity=1,
        delivery_date='05.11.2026',
        delivery_city='Владивосток',
        edit_field='высота_общая',
    )

    await intake._handle_edit_value_input(message, state, '1030 мм')
    data = await state.get_data()

    assert data['params']['высота_общая'] == '1030'
    assert state.state == IntakeForm.waiting_confirm
    assert 'Высота общая: 1030 мм' in message.answers[-1][0]


@pytest.mark.asyncio
async def test_edit_field_button_then_text_updates_value_and_returns_confirmation():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    await intake.on_edit_field(DummyCallback('edit_field:цвет', message=message), state)
    assert state.state == IntakeForm.waiting_edit_value

    await intake._handle_edit_value_input(message, state, 'шоколад')
    data = await state.get_data()

    assert data['params']['цвет'] == '8017'
    assert state.state == IntakeForm.waiting_confirm
    assert 'RAL 8017' in message.photos[-1][1]


@pytest.mark.asyncio
async def test_edit_ac_box_variant_uses_buttons_and_revalidates_facade():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        client_name='ООО Ромашка',
        object_name='ЖК Тест',
        quantity=2,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
    )

    await intake.on_edit_field(DummyCallback('edit_field:тип_короба', message=message), state)
    assert state.state == IntakeForm.waiting_edit_value
    assert message.answers[-1][0] == 'Выберите тип короба.'

    await intake.on_edit_ac_box_variant(DummyCallback('edit_ac_box_variant_with_extension', message=message), state)
    data = await state.get_data()

    assert data['params']['тип_короба'] == 'with_extension'
    assert state.state == IntakeForm.waiting_params
    assert data['missing'] == ['толщина_фасада']


@pytest.mark.asyncio
async def test_ac_box_edit_menu_renders_variant_in_russian():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '570',
            'высота': '630',
            'глубина': '900',
            'цвет': '7024',
            'тип_короба': 'with_extension',
            'толщина_фасада': '130',
            'толщина_кассеты': '0.8',
        },
        client_name='ООО Хамада',
        object_name='Дом 570',
        quantity=240,
        delivery_date='05.11.2026',
        delivery_city='Владивосток',
    )

    await intake.on_confirm_edit(DummyCallback('confirm_edit', message=message), state)

    text = message.answers[-1][0]
    assert '- Тип короба: С удлинителем' in text
    assert 'with_extension' not in text


@pytest.mark.asyncio
async def test_edit_delivery_date_rejects_invalid_value():
    state = DummyState()
    message = DummyMessage()
    await state.update_data(edit_field='delivery_date')

    await intake._handle_edit_value_input(message, state, 'tomorrow')

    assert message.answers == [('Неверный формат даты. Используйте ДД.ММ.ГГГГ.', {})]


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
    assert '- Высота общая: 1250 мм' in result['summary']
    assert '- Цвет: RAL 9005' in result['summary']
    assert '- Количество: 2' in result['summary']


@pytest.mark.parametrize(
    "fixture",
    build_product_intake_fixtures(),
    ids=lambda fixture: fixture.product.product_id,
)
@pytest.mark.asyncio
async def test_generated_product_fixture_reaches_confirmation_without_ollama(monkeypatch, fixture):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        '_call_ollama',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('Ollama should not be called')),
    )

    result = await intake.start_intake_flow(1, fixture.text, state)
    data = await state.get_data()

    if fixture.product.product_id == 'ac_boxes':
        assert result['status'] == 'need_params'
        assert result['missing'] == ['толщина_кассеты']
        assert state.state == IntakeForm.waiting_params
        return

    assert result['status'] == 'confirm_order'
    assert data['product_type'] == fixture.product.display_name
    assert data['missing'] == []
    assert data['client_name'] == 'ООО Автотест'
    assert data['object_name'] == 'ЖК Автотест'
    assert data['quantity'] == 3
    for param_name, expected_value in fixture.expected_params.items():
        assert data['params'][param_name] == expected_value
    assert state.state == IntakeForm.waiting_confirm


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
async def test_answer_missing_param_does_not_treat_company_as_city():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['client_name', 'delivery_city'],
        params={'длина': '3500'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, 'ООО Маринад')
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert data['client_name'] == 'ООО Маринад'
    assert data.get('delivery_city') is None
    assert data['missing'] == ['delivery_city']


@pytest.mark.asyncio
async def test_answer_missing_delivery_city_rejects_company_like_reply():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['delivery_city'],
        params={'длина': '3500'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, 'ООО Маринад')
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert data.get('delivery_city') is None
    assert data['missing'] == ['delivery_city']


@pytest.mark.asyncio
async def test_answer_missing_param_accepts_lowercase_object_and_standalone_city():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_BALCONIES,
        missing=['object_name', 'delivery_city'],
        params={'длина': '2000'},
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, 'жк Валентинка\nАртем')
    data = await state.get_data()

    assert result['status'] == 'ready'
    assert data['object_name'] == 'ЖК Валентинка'
    assert data['delivery_city'] == 'Артём'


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


def test_render_order_summary_uses_russian_labels_for_button_values():
    summary = intake._render_order_summary(
        {
            'product_type': intake.llm.PRODUCT_FLEXIBLE_BORDERS,
            'object_name': 'ЖК Тест',
            'client_name': 'ООО Ромашка',
            'client_phone': None,
            'quantity': 10,
            'delivery_date': '20.05.2026',
            'delivery_city': 'Хабаровск',
            'params': {'длина': '2000', 'высота': '120', 'тип_бордюра': 'l_bordure'},
        }
    )

    assert '- Тип бордюра: L-бордюр' in summary
    assert 'l_bordure' not in summary


def test_intake_callbacks_do_not_ack_with_empty_text():
    source = Path(intake.__file__).read_text(encoding='utf-8')

    assert 'await callback.answer()' not in source


@pytest.mark.asyncio
async def test_answer_missing_param_rejects_invalid_delivery_date():
    state = DummyState()
    await state.update_data(missing=['delivery_date'], params={}, retry_counts={})

    result = await intake.answer_missing_param(state, 'tomorrow')

    assert result['status'] == 'invalid_date'


def test_render_missing_prompt_groups_multiple_questions():
    prompt = intake._render_missing_prompt(['client_name', 'object_name', 'delivery_date', 'delivery_city'])

    assert 'Уточните пожалуйста несколько данных' in prompt
    assert 'Клиент' in prompt
    assert 'Объект' in prompt
    assert 'Желаемая дата поставки' in prompt
    assert 'Город поставки' in prompt
    assert 'Клиент: ООО Пример' in prompt
    assert '\nОбъект: ЖК Пример\n' in prompt


def test_completed_caption_stays_business_focused():
    caption = intake._render_completed_caption(
        {
            'status': 'completed',
            'request_id': 55,
            'row': 112,
            'yougile_task_id': 'ad730a1e-39cb-4b49-b9a2-714f5021b007',
            'acceptance_result': 'accepted',
        }
    )

    assert 'КП' in caption
    assert 'Google Таблицы' in caption
    assert 'YouGile' in caption
    assert 'request_id' not in caption
    assert 'ad730a1e' not in caption
    assert 'Артефакты' not in caption
    assert 'оркестратор' not in caption


@pytest.mark.asyncio
async def test_ac_box_illustration_is_sent_only_on_initial_missing_prompt(monkeypatch, tmp_path):
    illustration = tmp_path / 'ac-box.png'
    _write_png(illustration, (80, 80, 80))
    monkeypatch.setattr(intake.intake_rules, 'AC_BOX_ILLUSTRATION', illustration)

    initial = DummyMessage()
    await intake._send_intake_response(
        initial,
        {
            'status': 'need_params',
            'missing': ['delivery_city', 'ширина', 'высота', 'глубина'],
            'illustration_path': str(illustration),
        },
    )

    assert len(initial.photos) == 1
    assert initial.answers == []

    state = DummyState()
    follow_up = DummyMessage(text='Сергиев посад')
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        missing=['delivery_city', 'ширина', 'высота', 'глубина'],
        params={},
        retry_counts={},
        delivery_city=None,
    )

    await intake._handle_waiting_param_input(follow_up, state, 'Сергиев посад')
    data = await state.get_data()

    assert data['delivery_city'] == 'Сергиев Посад'
    assert follow_up.photos == []
    assert len(follow_up.answers) == 1
    assert 'Ширина' in follow_up.answers[0][0]


def test_llm_processing_text_mentions_queue_when_busy(monkeypatch):
    status = type("Status", (), {"state": "queued", "estimate_minutes": 5})()
    monkeypatch.setattr(intake.stt_llm_queue, "status_for_next_job", lambda: status)

    text = intake._llm_processing_text()

    assert "вы следующий" in text
    assert "~5 мин" in text


def test_llm_processing_text_uses_minutes_for_default_timeout(monkeypatch):
    status = type("Status", (), {"state": "idle", "estimate_minutes": 0})()
    monkeypatch.setattr(intake.stt_llm_queue, "status_for_next_job", lambda: status)

    text = intake._llm_processing_text()

    assert "до 5 мин" in text
    assert "сек" not in text


@pytest.mark.asyncio
async def test_on_text_collects_consecutive_manager_messages(monkeypatch):
    state = DummyState()
    first = DummyMessage(user_id=9, text="Код во корзины 240шт на один дом")
    second = DummyMessage(user_id=9, text="570*630*900")
    calls = []

    monkeypatch.setattr(intake, "TEXT_INTAKE_COLLECT_SECONDS", 0.01)
    monkeypatch.setattr(intake, "_offer_resume_if_needed", lambda *args: _async_value(False))

    async def fake_start(user_id, text, state, **kwargs):
        calls.append((user_id, text))
        return {"status": "captured"}

    async def fake_send(message, result):
        message.answers.append((f"status:{result['status']}", {}))

    monkeypatch.setattr(intake, "start_intake_flow", fake_start)
    monkeypatch.setattr(intake, "_send_intake_response", fake_send)

    task = asyncio.create_task(intake.on_text(first, state))
    await asyncio.sleep(0)
    await intake.on_collecting_intake_text(second, state)
    await task

    assert calls == [(9, "Код во корзины 240шт на один дом\n570*630*900")]
    assert first.answers[-1][0] == "status:captured"


def test_should_confirm_policy_table():
    product_config = registry.get_product(registry.PRODUCT_BALCONIES)

    assert intake.should_confirm(
        intake.llm.ExtractedField("20.05.2026", "regex", True),
        "delivery_date",
        product_config,
    ) is False
    assert intake.should_confirm(
        intake.llm.ExtractedField("ООО Тест", "llm", True),
        "client_name",
        product_config,
    ) is True
    assert intake.should_confirm(
        intake.llm.ExtractedField("Хабаровск", "llm", True),
        "delivery_city",
        product_config,
    ) is False
    assert intake.should_confirm(
        intake.llm.ExtractedField(None, "regex", False, "missing"),
        "delivery_city",
        product_config,
    ) is True
    assert intake.should_confirm(
        intake.llm.ExtractedField("Хабаровск", "default", True),
        "delivery_city",
        product_config,
    ) is False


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
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )

    async def fail_excel(*args, **kwargs):
        raise RuntimeError('excel down')

    monkeypatch.setattr(intake.excel, 'fill_and_export', fail_excel)

    result = await intake.continue_after_params(5, state)
    operations = await db.get_operation_log(1)

    assert result['status'] == 'error'
    assert result['error_type'] == 'excel'
    assert result['retry_action'] == intake.RETRY_BUTTON_TEXT
    assert [(item['stage'], item['status']) for item in operations] == [
        ('contact', 'completed'),
        ('excel', 'failed'),
    ]


@pytest.mark.asyncio
async def test_run_step_reuses_completed_external_operation():
    request_id = await db.create_request(user_id=5)
    await db.log_operation(request_id, "yougile_card", "completed", external_id="task-123")
    calls = []

    async def create_card(*args):
        calls.append(args)
        return "task-new"

    result = await intake._run_step(
        5,
        request_id,
        "yougile",
        create_card,
        intake.llm.PRODUCT_BALCONIES,
        "ООО Ромашка",
        "ЖК Тест",
        {},
        operation_stage="yougile_card",
    )
    operations = await db.get_operation_log(request_id)

    assert result == "task-123"
    assert calls == []
    assert [(item["stage"], item["status"], item["external_id"]) for item in operations] == [
        ("yougile_card", "completed", "task-123"),
        ("yougile_card", "skipped", "task-123"),
    ]


@pytest.mark.asyncio
async def test_contact_stage_is_reused_on_retry(monkeypatch):
    request_id = await db.create_request(user_id=5)
    await db.log_operation(request_id, "contact", "completed", external_id="77")
    calls = []

    async def create_contact():
        calls.append("called")
        return 88

    result = await intake._run_step(
        5,
        request_id,
        "contacts",
        create_contact,
        operation_stage="contact",
    )

    assert result == "77"
    assert calls == []


@pytest.mark.asyncio
async def test_retry_after_partial_external_success_reuses_completed_stages(monkeypatch, fake_fitz_renderer):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    monkeypatch.setattr(intake.drawing_selector, 'fitz', fake_fitz_renderer())
    await state.update_data(
        request_id=request_id,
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
    calls: list[str] = []
    pdf_attempts = 0

    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: _async_value({'id': 9}))
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )

    async def fake_excel(product_type, params, drawing_path, output_pdf, order_meta):
        calls.append('excel')
        _write_valid_pdf(Path(output_pdf), "retry-test")

    async def fake_sheets(*args):
        calls.append('sheets')
        return 12

    async def fake_card(*args):
        calls.append('yougile_card')
        return 'task-123'

    async def fake_pdf(*args):
        nonlocal pdf_attempts
        pdf_attempts += 1
        calls.append('yougile_pdf')
        if pdf_attempts == 1:
            raise RuntimeError('upload failed')
        return 'https://example.test/kp.pdf'

    monkeypatch.setattr(intake.excel, 'fill_and_export', fake_excel)
    monkeypatch.setattr(intake.sheets, 'write_kp_date', fake_sheets)
    monkeypatch.setattr(intake.yougile, 'create_card', fake_card)
    monkeypatch.setattr(intake.yougile, 'attach_offer_pdf', fake_pdf)

    first = await intake.continue_after_params(5, state)
    second = await intake.continue_after_params(5, state)
    operations = await db.get_operation_log(request_id)

    assert first['status'] == 'error'
    assert first['error_type'] == 'yougile'
    assert second['status'] == 'completed'
    assert calls == ['excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_pdf']
    assert [(item['stage'], item['status'], item['external_id']) for item in operations] == [
        ('contact', 'completed', '9'),
        ('excel', 'completed', None),
        ('sheets', 'completed', '12'),
        ('yougile_card', 'completed', 'task-123'),
        ('yougile_pdf', 'failed', None),
        ('contact', 'skipped', '9'),
        ('excel', 'skipped', None),
        ('sheets', 'skipped', '12'),
        ('yougile_card', 'skipped', 'task-123'),
        ('yougile_pdf', 'completed', 'https://example.test/kp.pdf'),
    ]


@pytest.mark.asyncio
async def test_retry_button_restores_latest_draft_after_restart(monkeypatch):
    state = DummyState()
    request_id = await db.create_request(user_id=5, status='error', error_type='sheets')
    await db.save_request_draft(
        request_id=request_id,
        user_id=5,
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '900',
            'высота': '600',
            'глубина': '550',
            'цвет': '7024',
            'тип_короба': 'without_extension',
            'толщина_кассеты': '0.8',
        },
        order_meta={
            'client_name': 'ООО Ромашка',
            'client_phone': None,
            'delivery_city': 'Владивосток',
            'delivery_date': '20.05.2026',
            'object_name': 'ЖК Тест',
            'quantity': 10,
        },
    )
    restored: dict[str, object] = {}

    async def fake_continue(user_id, state):
        restored.update(await state.get_data())
        return {'status': 'completed', 'pdf_path': 'missing-offer.pdf'}

    monkeypatch.setattr(intake, 'continue_after_params', fake_continue)
    callback = DummyCallback('retry', message=DummyMessage(user_id=5), user_id=5)

    await intake.on_retry(callback, state)

    assert restored['request_id'] == request_id
    assert restored['product_type'] == intake.llm.PRODUCT_AC_BOXES
    assert restored['client_name'] == 'ООО Ромашка'
    assert callback.answers == [('Повторяю шаги', {})]


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_completed_status_when_pdf_is_missing(monkeypatch):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    await state.update_data(
        request_id=request_id,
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
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: _async_value({'id': 9}))
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )
    pdf_path = Path(intake._build_offer_pdf_path(await state.get_data(), request_id))
    if pdf_path.exists():
        pdf_path.unlink()

    monkeypatch.setattr(intake.excel, 'fill_and_export', lambda *args: _async_value(None))
    monkeypatch.setattr(intake.sheets, 'write_kp_date', lambda *args: _async_value(12))
    monkeypatch.setattr(intake.yougile, 'create_card', lambda *args: _async_value('task-123'))
    monkeypatch.setattr(intake.yougile, 'attach_offer_pdf', lambda *args: _async_value('https://example.test/kp.pdf'))

    result = await intake.continue_after_params(5, state)
    requests = await db.get_requests_for_report(__import__('datetime').date.today(), __import__('datetime').date.today())

    assert result['status'] == 'error'
    assert result['error_type'] == 'artifact_acceptance'
    assert result['acceptance_result'] == 'needs_rework'
    assert 'artifact-acceptance-qa' in result['selected_skills']
    assert any(blocker.startswith('missing_pdf:') for blocker in result['blockers'])
    assert requests[0]['status'] == 'error'


@pytest.mark.asyncio
async def test_retry_after_artifact_acceptance_gap_regenerates_pdf_only(monkeypatch, fake_fitz_renderer):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    monkeypatch.setattr(intake.drawing_selector, 'fitz', fake_fitz_renderer())
    await state.update_data(
        request_id=request_id,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        client_name='ООО Ромашка',
        client_phone='+79990000000',
        object_name='ЖК Acceptance Retry',
        quantity=1,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        defaults_confirmed=True,
        drawing_path=None,
    )
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: _async_value({'id': 9}))
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )
    pdf_path = Path(intake._build_offer_pdf_path(await state.get_data(), request_id))
    if pdf_path.exists():
        pdf_path.unlink()

    calls: list[str] = []
    excel_attempts = 0

    async def fake_excel(product_type, params, drawing_path, output_pdf, order_meta):
        nonlocal excel_attempts
        excel_attempts += 1
        calls.append('excel')
        if excel_attempts == 2:
            _write_valid_pdf(Path(output_pdf), "retry-acceptance")

    async def fake_sheets(*args):
        calls.append('sheets')
        return 12

    async def fake_card(*args):
        calls.append('yougile_card')
        return 'task-123'

    async def fake_pdf(*args):
        calls.append('yougile_pdf')
        return 'https://example.test/kp.pdf'

    monkeypatch.setattr(intake.excel, 'fill_and_export', fake_excel)
    monkeypatch.setattr(intake.sheets, 'write_kp_date', fake_sheets)
    monkeypatch.setattr(intake.yougile, 'create_card', fake_card)
    monkeypatch.setattr(intake.yougile, 'attach_offer_pdf', fake_pdf)

    try:
        first = await intake.continue_after_params(5, state)
        second = await intake.continue_after_params(5, state)
        operations = await db.get_operation_log(request_id)

        assert first['status'] == 'error'
        assert first['error_type'] == 'artifact_acceptance'
        assert any(blocker.startswith('missing_pdf:') for blocker in first['blockers'])
        assert second['status'] == 'completed'
        assert second['acceptance_result'] == 'accepted'
        assert pdf_path.exists()
        assert calls == ['excel', 'sheets', 'yougile_card', 'yougile_pdf', 'excel']
        assert [(item['stage'], item['status'], item['external_id']) for item in operations] == [
            ('contact', 'completed', '9'),
            ('excel', 'completed', None),
            ('sheets', 'completed', '12'),
            ('yougile_card', 'completed', 'task-123'),
            ('yougile_pdf', 'completed', 'https://example.test/kp.pdf'),
            ('contact', 'skipped', '9'),
            ('excel', 'completed', None),
            ('sheets', 'skipped', '12'),
            ('yougile_card', 'skipped', 'task-123'),
            ('yougile_pdf', 'skipped', 'https://example.test/kp.pdf'),
        ]
    finally:
        if pdf_path.exists():
            pdf_path.unlink()


@pytest.mark.asyncio
async def test_artifact_acceptance_requires_drawing_upload_when_drawing_exists(tmp_path):
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    _write_valid_pdf(pdf_path, "artifact-test")
    drawing_path.write_bytes(b'drawing')
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert 'missing_operation:yougile_drawing' in result['blockers']
    assert result['manifest']['drawing_required'] is True
    assert result['manifest']['drawing_selection']['selected_image_path'] == str(drawing_path)


@pytest.mark.asyncio
async def test_artifact_acceptance_warns_when_drawing_selection_is_missing(monkeypatch, tmp_path, fake_fitz_renderer):
    request_id = await db.create_request(user_id=5)
    monkeypatch.setattr(intake.drawing_selector, 'fitz', fake_fitz_renderer())
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    _write_valid_pdf(pdf_path, "artifact-test")
    drawing_path.write_bytes(b'drawing')
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
    )

    assert result['acceptance_result'] == 'accepted'
    assert 'drawing_selection_missing' in result['warnings']
    assert result['manifest']['drawing_selection'] is None


@pytest.mark.asyncio
async def test_artifact_acceptance_reads_excel_drawing_manifest(monkeypatch, tmp_path):
    try:
        from PIL import Image
    except Exception:
        pytest.skip("Pillow is unavailable")
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    _write_valid_pdf(pdf_path, "artifact-test")
    _write_png(drawing_path, (220, 30, 30))
    page_image = Image.new("RGB", (100, 100), (255, 255, 255))
    drawing_image = Image.open(drawing_path).convert("RGB")
    page_image.paste(drawing_image, (30, 30))
    monkeypatch.setattr(intake.drawing_selector, 'fitz', _fake_fitz_for_page_image(page_image))
    intake.excel._write_artifact_manifest(
        pdf_path,
        {
            'inserted': True,
            'placement': {'left': 1.0, 'top': 2.0, 'width': 100.0, 'height': 50.0},
            'anchor': {'left': 0.0, 'top': 0.0, 'width': 200.0, 'height': 100.0},
            'image_aspect_ratio': 2.0,
            'placement_aspect_ratio': 2.0,
        },
    )
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'accepted'
    assert result['manifest']['drawing_excel_placement']['inserted'] is True
    assert 'drawing_excel_manifest_missing' not in result['warnings']


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_when_excel_did_not_insert_drawing(tmp_path):
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    _write_valid_pdf(pdf_path, "artifact-test")
    _write_png(drawing_path, (220, 30, 30))
    intake.excel._write_artifact_manifest(
        pdf_path,
        {'inserted': False, 'reason': 'drawing_anchor_missing'},
    )
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert 'drawing_not_inserted_in_excel:drawing_anchor_missing' in result['blockers']


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_when_drawing_overlaps_offer_content(tmp_path):
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    _write_valid_pdf(pdf_path, "artifact-test")
    _write_png(drawing_path, (220, 30, 30))
    intake.excel._write_artifact_manifest(
        pdf_path,
        {
            'inserted': True,
            'placement': {'left': 20.0, 'top': 30.0, 'width': 200.0, 'height': 100.0},
            'anchor': {'left': 10.0, 'top': 20.0, 'width': 300.0, 'height': 200.0},
            'image_aspect_ratio': 2.0,
            'placement_aspect_ratio': 2.0,
            'forbidden_zones': [
                {'name': 'ТАБЛИЦА_КП', 'left': 100.0, 'top': 60.0, 'width': 80.0, 'height': 80.0}
            ],
        },
    )
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert 'drawing_overlaps_offer_content:ТАБЛИЦА_КП' in result['blockers']


def test_drawing_excel_placement_accepts_centered_aspect_preserving_placement():
    result = intake._check_drawing_excel_placement(
        {
            'inserted': True,
            'placement': {'left': 20.0, 'top': 30.0, 'width': 200.0, 'height': 100.0},
            'anchor': {'left': 10.0, 'top': 20.0, 'width': 300.0, 'height': 200.0},
            'image_aspect_ratio': 2.0,
            'placement_aspect_ratio': 2.0,
        }
    )

    assert result is None


def test_drawing_excel_placement_blocks_outside_anchor_and_distortion():
    outside = intake._check_drawing_excel_placement(
        {
            'inserted': True,
            'placement': {'left': 20.0, 'top': 30.0, 'width': 400.0, 'height': 100.0},
            'anchor': {'left': 10.0, 'top': 20.0, 'width': 300.0, 'height': 200.0},
            'image_aspect_ratio': 4.0,
            'placement_aspect_ratio': 4.0,
        }
    )
    distorted = intake._check_drawing_excel_placement(
        {
            'inserted': True,
            'placement': {'left': 20.0, 'top': 30.0, 'width': 200.0, 'height': 100.0},
            'anchor': {'left': 10.0, 'top': 20.0, 'width': 300.0, 'height': 200.0},
            'image_aspect_ratio': 1.0,
            'placement_aspect_ratio': 2.0,
        }
    )

    assert outside == 'drawing_excel_placement_outside_anchor'
    assert distorted == 'drawing_excel_aspect_ratio_distorted'


def test_drawing_excel_placement_blocks_forbidden_zone_overlap():
    result = intake._check_drawing_excel_placement(
        {
            'inserted': True,
            'placement': {'left': 20.0, 'top': 30.0, 'width': 200.0, 'height': 100.0},
            'anchor': {'left': 10.0, 'top': 20.0, 'width': 300.0, 'height': 200.0},
            'image_aspect_ratio': 2.0,
            'placement_aspect_ratio': 2.0,
            'forbidden_zones': [
                {'name': 'ТАБЛИЦА_КП', 'left': 100.0, 'top': 60.0, 'width': 80.0, 'height': 80.0}
            ],
        }
    )

    assert result == 'drawing_overlaps_offer_content:ТАБЛИЦА_КП'


@pytest.mark.asyncio
async def test_artifact_acceptance_accepts_visible_drawing_in_pdf(monkeypatch, tmp_path):
    try:
        from PIL import Image
    except Exception:
        pytest.skip("Pillow is unavailable")
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    pdf_path.write_bytes(b'%PDF-1.4 fake-rendered')
    _write_png(drawing_path, (220, 30, 30))
    page_image = Image.new("RGB", (100, 100), (255, 255, 255))
    drawing_image = Image.open(drawing_path).convert("RGB")
    page_image.paste(drawing_image, (30, 30))
    monkeypatch.setattr(intake.drawing_selector, 'fitz', _fake_fitz_for_page_image(page_image))
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'accepted'
    assert result['manifest']['drawing_visual']['checked'] is True
    assert result['manifest']['drawing_visual']['found'] is True


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_when_drawing_is_not_visible_in_pdf(monkeypatch, tmp_path):
    try:
        from PIL import Image
    except Exception:
        pytest.skip("Pillow is unavailable")
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    drawing_path = tmp_path / 'drawing.png'
    pdf_path.write_bytes(b'%PDF-1.4 fake-rendered')
    _write_png(drawing_path, (220, 30, 30))
    page_image = Image.new("RGB", (100, 100), (255, 255, 255))
    monkeypatch.setattr(intake.drawing_selector, 'fitz', _fake_fitz_for_page_image(page_image))
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf', 'yougile_drawing'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=str(drawing_path),
        drawing_selection={'selected_image_path': str(drawing_path), 'source_path': str(drawing_path)},
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert any(blocker.startswith('drawing_not_visible_in_pdf:') for blocker in result['blockers'])
    assert result['manifest']['drawing_visual']['checked'] is True
    assert result['manifest']['drawing_visual']['found'] is False


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_unrenderable_pdf(monkeypatch, tmp_path):
    class BrokenFitz:
        class Matrix:
            def __init__(self, *_args):
                pass

        @staticmethod
        def open(_path):
            raise ValueError("broken pdf")

    monkeypatch.setattr(intake.drawing_selector, 'fitz', BrokenFitz)
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'broken.pdf'
    pdf_path.write_bytes(b'%PDF-1.4 broken')
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=None,
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert any(blocker.startswith('pdf_not_renderable:') for blocker in result['blockers'])
    assert result['manifest']['pdf_render']['checked'] is True
    assert result['manifest']['pdf_render']['rendered_first_page'] is False


@pytest.mark.asyncio
async def test_artifact_acceptance_blocks_when_pdf_renderer_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(intake.drawing_selector, 'fitz', None)
    request_id = await db.create_request(user_id=5)
    pdf_path = tmp_path / 'offer.pdf'
    pdf_path.write_bytes(b'%PDF-1.4 renderer-unavailable')
    for stage in ('contact', 'excel', 'sheets', 'yougile_card', 'yougile_pdf'):
        await db.log_operation(request_id, stage, 'completed', external_id=f'{stage}-id')

    result = await intake._accept_order_artifacts(
        request_id=request_id,
        pdf_path=str(pdf_path),
        row=12,
        yougile_task_id='task-123',
        yougile_offer_url='https://example.test/kp.pdf',
        drawing_path=None,
    )

    assert result['acceptance_result'] == 'needs_rework'
    assert 'pdf_render_unavailable:PyMuPDF' in result['blockers']
    assert result['manifest']['pdf_render']['checked'] is False


@pytest.mark.asyncio
async def test_continue_after_params_saves_draft_and_stops_on_excel_preflight(monkeypatch):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    await state.update_data(
        request_id=request_id,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        client_name='ООО Ромашка',
        client_phone='+79990000000',
        object_name='ЖК Тест',
        quantity=1,
        delivery_date='20.05.2026',
        delivery_city='Хабаровск',
        defaults_confirmed=True,
        drawing_path='data/temp/drawing.pdf',
    )
    contact_calls = []
    monkeypatch.setattr(
        intake.contacts,
        'search_contact',
        lambda name: contact_calls.append(name) or _async_value(None),
    )
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(
            False,
            "excel_com_unavailable",
            "xlwings is unavailable",
        ),
    )

    result = await intake.continue_after_params(5, state)
    draft = await db.get_request_draft(request_id)

    assert result['status'] == 'error'
    assert result['error_type'] == 'excel_com_unavailable'
    assert contact_calls == []
    assert draft is not None
    assert draft['product_type'] == intake.llm.PRODUCT_BALCONIES
    assert draft['params'] == {
        'длина': '2000',
        'высота_общая': intake.BALCONY_DEFAULT_HEIGHT,
        'цвет': intake.BALCONY_DEFAULT_COLOR,
        'количество': '1',
    }
    assert draft['order_meta']['client_name'] == 'ООО Ромашка'
    assert draft['order_meta']['delivery_city'] == 'Хабаровск'


@pytest.mark.asyncio
async def test_dry_run_skips_external_writes(monkeypatch):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    await state.update_data(
        request_id=request_id,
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
        dry_run=True,
    )
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: (_ for _ in ()).throw(AssertionError("contacts should not be called")))
    monkeypatch.setattr(intake.excel, 'check_excel_available', lambda product_type: (_ for _ in ()).throw(AssertionError("excel should not be called")))

    result = await intake.continue_after_params(5, state)
    operations = await db.get_operation_log(request_id)
    draft = await db.get_request_draft(request_id)

    assert result['status'] == 'dry_run_completed'
    assert result['product_type'] == intake.llm.PRODUCT_BALCONIES
    assert operations == []
    assert draft is not None
    assert draft['status'] == 'completed'


@pytest.mark.asyncio
async def test_dry_run_start_keeps_confirmation_buttons(monkeypatch):
    state = DummyState()
    text = (
        'Ограждения для застеклённых лоджий. Объект: ЖК Тест. Клиент: ООО Ромашка. '
        'Количество: 1. Длина: 2000. Желаемая дата поставки: 20.05.2026. '
        'Город поставки: Хабаровск.'
    )
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: (_ for _ in ()).throw(AssertionError("contacts should not be called")))
    monkeypatch.setattr(intake.excel, 'check_excel_available', lambda product_type: (_ for _ in ()).throw(AssertionError("excel should not be called")))

    result = await intake.start_intake_flow(5, text, state, dry_run=True)
    data = await state.get_data()

    assert result['status'] == 'confirm_order'
    assert data['dry_run'] is True
    assert state.state == IntakeForm.waiting_confirm


@pytest.mark.asyncio
async def test_dry_run_freeform_multiline_ac_box_asks_to_confirm_unlabeled_dimensions(monkeypatch):
    state = DummyState()
    text = '\n'.join(
        [
            'Короба кондиционеров',
            'ЖК Восток',
            'ООО Монтаж',
            '+7 999 123-45-67',
            '1000х700х600',
            'цвет графит',
            '2 шт',
            'без удлинителя',
            '20.05.2026',
            'г. Владивосток',
        ]
    )
    monkeypatch.setattr(
        intake.llm,
        '_call_ollama',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('Ollama should not be called')),
    )

    result = await intake.start_intake_flow(5, text, state, dry_run=True)
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert state.state == IntakeForm.waiting_params
    assert data['dry_run'] is True
    assert data['product_type'] == intake.llm.PRODUCT_AC_BOXES
    assert data['params'] == {
        'ширина': '1000',
        'высота': '700',
        'глубина': '600',
        '_dimensions_order_unconfirmed': '1000×700×600',
        'цвет': '7024',
        'тип_короба': 'without_extension',
    }
    assert data['client_phone'] == '+79991234567'
    assert data['missing'] == ['размеры_короба', 'толщина_кассеты']


@pytest.mark.asyncio
async def test_ac_box_dimension_confirmation_accepts_yes_and_cassette_default():
    state = DummyState()
    await state.update_data(
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={
            'ширина': '1000',
            'высота': '700',
            'глубина': '600',
            '_dimensions_order_unconfirmed': '1000×700×600',
            'цвет': '7024',
            'тип_короба': 'without_extension',
        },
        missing=['размеры_короба', 'толщина_кассеты'],
        retry_counts={},
    )

    result = await intake.answer_missing_param(state, 'да')
    data = await state.get_data()

    assert result['status'] == 'need_params'
    assert result['missing'] == ['толщина_кассеты']
    assert '_dimensions_order_unconfirmed' not in data['params']

    result = await intake.answer_missing_param(state, '0,8')
    data = await state.get_data()

    assert result['status'] == 'ready'
    assert data['params']['толщина_кассеты'] == '0.8'


@pytest.mark.asyncio
async def test_dryrun_command_text_is_readable_for_admin_errors():
    state = DummyState()
    denied = DummyMessage(user_id=999, text='/dryrun test')

    await intake.on_dryrun(denied, state)

    assert denied.answers == [("Нет доступа.", {})]

    missing_text = DummyMessage(user_id=intake.config.ADMIN_TELEGRAM_ID, text='/dryrun')

    await intake.on_dryrun(missing_text, state)

    assert missing_text.answers == [("Пример: /dryrun Тип продукта: Короба. Объект: ...", {})]


@pytest.mark.asyncio
async def test_resume_draft_restores_state_and_continues(monkeypatch, fake_fitz_renderer):
    state = DummyState()
    request_id = await db.create_request(user_id=5)
    monkeypatch.setattr(intake.drawing_selector, 'fitz', fake_fitz_renderer())
    await db.save_request_draft(
        request_id=request_id,
        user_id=5,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={
            'длина': '2000',
            'высота_общая': intake.BALCONY_DEFAULT_HEIGHT,
            'цвет': intake.BALCONY_DEFAULT_COLOR,
            'количество': '1',
        },
        order_meta={
            'object_name': 'ЖК Тест',
            'client_name': 'ООО Ромашка',
            'client_phone': '+79990000000',
            'quantity': 1,
            'delivery_date': '20.05.2026',
            'delivery_city': 'Хабаровск',
        },
    )
    monkeypatch.setattr(intake.contacts, 'search_contact', lambda name: _async_value({'id': 9}))
    monkeypatch.setattr(
        intake.excel,
        'check_excel_available',
        lambda product_type: intake.excel.ExcelAvailability(True),
    )
    async def fake_resume_excel(product_type, params, drawing_path, output_pdf, order_meta):
        _write_valid_pdf(Path(output_pdf), "resume-test")

    monkeypatch.setattr(intake.excel, 'fill_and_export', fake_resume_excel)
    monkeypatch.setattr(intake.sheets, 'write_kp_date', lambda *args: _async_value(12))
    monkeypatch.setattr(intake.yougile, 'create_card', lambda *args: _async_value('task-123'))
    monkeypatch.setattr(intake.yougile, 'attach_offer_pdf', lambda *args: _async_value('https://example.test/kp.pdf'))

    result = await intake.resume_draft(5, state, request_id=request_id)
    draft = await db.get_request_draft(request_id)

    assert result['status'] == 'completed'
    assert result['row'] == 12
    assert result['yougile_task_id'] == 'task-123'
    assert draft is not None
    assert draft['status'] == 'completed'


@pytest.mark.asyncio
async def test_new_text_offers_resume_when_draft_exists():
    state = DummyState()
    message = DummyMessage(user_id=5, text='Новая заявка')
    request_id = await db.create_request(user_id=5)
    await db.save_request_draft(
        request_id=request_id,
        user_id=5,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        order_meta={'client_name': 'ООО Ромашка'},
        status='draft',
    )

    handled = await intake._offer_resume_if_needed(message, state, 'Новая заявка')
    data = await state.get_data()

    assert handled is True
    assert state.state == IntakeForm.waiting_resume_confirm
    assert data['pending_resume_request_id'] == request_id
    assert data['pending_intake_text'] == 'Новая заявка'
    assert 'Есть незавершённая заявка' in message.answers[-1][0]


@pytest.mark.asyncio
async def test_new_text_does_not_offer_resume_for_cancelled_draft():
    state = DummyState()
    message = DummyMessage(user_id=5, text='Новая заявка')
    request_id = await db.create_request(user_id=5)
    await db.save_request_draft(
        request_id=request_id,
        user_id=5,
        product_type=intake.llm.PRODUCT_BALCONIES,
        params={'длина': '2000'},
        order_meta={'client_name': 'ООО Ромашка'},
        status='cancelled',
    )

    handled = await intake._offer_resume_if_needed(message, state, 'Новая заявка')

    assert handled is False
    assert state.state is None
    assert message.answers == []


@pytest.mark.asyncio
async def test_cancelall_then_new_ready_intake_does_not_offer_cancelled_draft(monkeypatch):
    state = DummyState()
    old_request_id = await db.create_request(user_id=5)
    await db.save_request_draft(
        request_id=old_request_id,
        user_id=5,
        product_type=intake.llm.PRODUCT_AC_BOXES,
        params={'ширина': '500'},
        order_meta={'client_name': 'ООО Старый заказ'},
        status='draft',
    )
    await state.update_data(request_id=old_request_id)
    await state.set_state(IntakeForm.waiting_params)

    cancel_message = DummyMessage(user_id=5, text='/cancelall')
    await intake.on_cancel_all(cancel_message, state)

    calls = []

    async def fake_start(user_id, text, state, **kwargs):
        calls.append((user_id, text))
        return {'status': 'need_params', 'missing': ['client_name']}

    monkeypatch.setattr(intake, '_wait_for_stable_intake_text', lambda state: _async_value(True))
    monkeypatch.setattr(intake, 'start_intake_flow', fake_start)

    new_message = DummyMessage(user_id=5, text='посчитай короба 50 штук белые')
    await intake.on_text(new_message, state)
    draft = await db.get_request_draft(old_request_id)
    state_data = await state.get_data()
    answers = [text for text, _kwargs in new_message.answers]

    assert draft is not None
    assert draft['status'] == 'cancelled'
    assert calls == [(5, 'посчитай короба 50 штук белые')]
    assert 'pending_resume_request_id' not in state_data
    assert not any('Есть незавершённая заявка' in text for text in answers)


@pytest.mark.asyncio
async def test_resume_new_starts_pending_text(monkeypatch):
    state = DummyState()
    message = DummyMessage(user_id=5)
    callback = DummyCallback('resume_new', message=message, user_id=5)
    await state.update_data(pending_intake_text='Короба кондиционеров')
    calls = []

    async def fake_start(user_id, text, state, **kwargs):
        calls.append((user_id, text))
        return {'status': 'need_params', 'missing': ['client_name']}

    monkeypatch.setattr(intake, 'start_intake_flow', fake_start)

    await intake.on_resume_new(callback, state)

    assert calls == [(5, 'Короба кондиционеров')]
    assert message.answers[-1][0] == intake._render_missing_prompt(['client_name'])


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
    _write_valid_pdf(pdf_path)
    try:
        await intake._send_intake_response(
            message,
            {
                'status': 'completed',
                'pdf_path': str(pdf_path),
                'request_id': 55,
                'row': 112,
                'yougile_task_id': 'task-123',
                'yougile_offer_url': 'https://example.test/kp.pdf',
                'acceptance_result': 'accepted',
            },
        )

        assert len(message.documents) == 1
        assert 'КП' in message.documents[0][1]
        assert 'строка 112' in message.documents[0][1]
        assert 'Google Таблицы' in message.documents[0][1]
        assert 'YouGile' in message.documents[0][1]
        assert 'request_id' not in message.documents[0][1]
        assert 'task-123' not in message.documents[0][1]
        assert 'Артефакты' not in message.documents[0][1]
        assert 'оркестратором' not in message.documents[0][1]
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


@pytest.mark.asyncio
async def test_artifact_acceptance_error_notifies_admin_with_blockers():
    message = DummyMessage(user_id=7)

    await intake._send_intake_response(
        message,
        {
            'status': 'error',
            'request_id': 55,
            'error_type': 'artifact_acceptance',
            'selected_skills': ('intake-field-extraction', 'artifact-acceptance-qa'),
            'acceptance_result': 'needs_rework',
            'blockers': ['missing_pdf:data/temp/offer.pdf'],
            'warnings': ['drawing_source_missing:data/temp/drawing.png'],
        },
    )

    assert len(message.answers) == 1
    assert len(message.bot.sent_messages) == 1
    admin_text = message.bot.sent_messages[0][1]
    assert 'Этап: artifact_acceptance' in admin_text
    assert 'Acceptance result: needs_rework' in admin_text
    assert 'Selected skills: intake-field-extraction, artifact-acceptance-qa' in admin_text
    assert '- missing_pdf:data/temp/offer.pdf' in admin_text
    assert '- drawing_source_missing:data/temp/drawing.png' in admin_text


async def _async_value(value):
    return value
