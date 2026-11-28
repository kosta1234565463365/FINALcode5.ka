# bot/fsm.py v1.0 CANON — StatesGroup всех веток (никаких словарей в RAM)
from aiogram.fsm.state import State, StatesGroup

class Onboard(StatesGroup):
    city = State(); tariff = State(); pay_wait = State()

class Seeker(StatesGroup):
    manual = State()

class Radar(StatesGroup):
    manual = State()

class StoreForm(StatesGroup):
    link = State(); code = State(); task_text = State()

class Support(StatesGroup):
    text = State()

class ErrorReport(StatesGroup):
    text = State()

class Tester(StatesGroup):
    tsd = State(); paper = State(); stock = State(); photo = State()

class Operator(StatesGroup):
    reply = State(); search = State(); template = State()

class Accountant(StatesGroup):
    receipt = State(); search = State(); refund_reason = State(); task = State()

class TariffEdit(StatesGroup):
    name = State(); price = State(); days = State(); stores = State(); radars = State()

class TextEdit(StatesGroup):
    value = State()

class Channel(StatesGroup):
    post_text = State(); edit_text = State(); schedule = State()

class MassCall(StatesGroup):
    percent = State()

class Access(StatesGroup):
    username = State(); fullname = State(); code = State()

class Team(StatesGroup):
    task_text = State()

class Filters(StatesGroup):
    value = State()

class Sim(StatesGroup):
    count = State()
