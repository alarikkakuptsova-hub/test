from aiogram.fsm.state import State, StatesGroup


class IntakeForm(StatesGroup):
    waiting_product_type = State()
    waiting_params = State()
    waiting_confirm = State()
    waiting_client_name = State()
    waiting_client_confirm = State()
    waiting_cancel_confirm = State()
    waiting_drawing = State()
    waiting_next_date = State()
    waiting_defaults_confirm = State()
    waiting_default_height = State()
    waiting_default_color = State()


class DigestCallback(StatesGroup):
    waiting_reschedule_date = State()
    waiting_assign_step = State()
    waiting_assign_date = State()


class ReportState(StatesGroup):
    waiting_dates = State()
