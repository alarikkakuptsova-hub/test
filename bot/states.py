from aiogram.fsm.state import State, StatesGroup


class IntakeForm(StatesGroup):
    waiting_intake_collect = State()
    waiting_product_type = State()
    waiting_params = State()
    waiting_resume_confirm = State()
    waiting_confirm = State()
    waiting_client_name = State()
    waiting_client_confirm = State()
    waiting_edit_value = State()
    waiting_cancel_confirm = State()
    waiting_drawing = State()
    waiting_drawing_decision = State()
    waiting_drawing_upload = State()
    waiting_drawing_page = State()
    waiting_next_date = State()
    waiting_defaults_confirm = State()
    waiting_default_height = State()
    waiting_default_color = State()


class DigestCallback(StatesGroup):
    waiting_reschedule_date = State()


class ReportState(StatesGroup):
    waiting_dates = State()
