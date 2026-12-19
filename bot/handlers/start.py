# bot/handlers/start.py v3.0 — бесплатный доступ; онбординг в чате: город / геолокация / список городов
import re
from aiogram import Router, F
from aiogram.filters import CommandStart, StateFilter
from aiogram.types import (Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
                           ReplyKeyboardRemove)
from aiogram.fsm.context import FSMContext
from core import db
from core import config as cfg
from bot import keyboards as kb
from bot import fsm

router = Router()
DEEP = re.compile(r"^(ref|post)_([A-Za-z0-9_-]{1,64})$")
FREE_DAYS = 3650


def role_of(uid: int) -> str:
    if uid == cfg.owner_id():
        return "owner"
    st = db.get_staff(uid)
    return st["role"] if st else "user"


async def _panel(bot, uid, text, markup):
    u = db.get_user(uid)
    mid = u["panel_msg_id"] if u else None
    if mid:
        try:
            await bot.edit_message_text(text, chat_id=uid, message_id=mid, reply_markup=markup)
            return mid
        except Exception:
            try:
                await bot.delete_message(uid, mid)
            except Exception:
                pass
    m = await bot.send_message(uid, text, reply_markup=markup)
    db.set_user_field(uid, "panel_msg_id", m.message_id)
    return m.message_id


def _free_activate(uid):
    c = db.get_conn()
    c.execute("""UPDATE users SET active_until=MAX(COALESCE(active_until,0), ?)
                 WHERE user_id=? AND role='user'""", (db.now_ts() + FREE_DAYS * 86400, uid))
    c.commit()
    c.close()


def _kick_parser():
    c = db.get_conn()
    c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES ('magnit_kick_ts',?)", (str(db.now_ts()),))
    c.commit()
    c.close()


def _top_cities():
    c = db.get_conn()
    rows = c.execute("""SELECT city FROM stores
        WHERE COALESCE(city,'')!='' AND status IN ('active','expected','alarm')
        GROUP BY city ORDER BY COUNT(*) DESC LIMIT 12""").fetchall()
    c.close()
    return [r["city"] for r in rows]


def _match_city(text):
    t = (text or "").strip().lower()
    if not t:
        return None
    c = db.get_conn()
    r = c.execute("SELECT city FROM stores WHERE lower(city)=? AND COALESCE(city,'')!='' LIMIT 1",
                  (t,)).fetchone()
    if not r:
        r = c.execute("""SELECT city FROM stores WHERE lower(city) LIKE ? AND COALESCE(city,'')!=''
                         GROUP BY city ORDER BY COUNT(*) DESC LIMIT 1""", (t + "%",)).fetchone()
    c.close()
    return r["city"] if r else None


def _set_city(uid, city):
    db.set_user_field(uid, "city", city)
    _kick_parser()


def _set_geo(uid, lat, lon):
    c = db.get_conn()
    c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES (?,?)", (f"ugeo:{uid}", f"{lon},{lat}"))
    r = c.execute("""SELECT city FROM stores WHERE COALESCE(city,'')!=''
                     AND lat IS NOT NULL AND lon IS NOT NULL
                     ORDER BY (lat-?)*(lat-?) + (lon-?)*(lon-?)*0.31 LIMIT 1""",
                  (lat, lat, lon, lon)).fetchone()
    c.commit()
    c.close()
    if r:
        db.set_user_field(uid, "city", r["city"])
    _kick_parser()


def _cities_kb():
    btns = [(f"🏙 {c}", f"onb:city:{c}") for c in _top_cities()]
    btns += [("✏️ Написать город сообщением", "onb:write"), ("⏭ Пропустить", "onb:skip")]
    return kb._kb(btns, 2)


async def show_onboarding(bot, uid, state):
    await state.set_state(fsm.Onboard.city)
    rk = ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="📍 Отправить геолокацию", request_location=True)],
        [KeyboardButton(text="🏙 Выбрать город из списка")],
        [KeyboardButton(text="⏭ Пропустить")]],
        resize_keyboard=True, one_time_keyboard=True)
    await bot.send_message(
        uid, "👋 Привет! Я бесплатно слежу за скидками «Пятёрочки» и «Магнита» рядом с тобой.\n\n"
             "Чтобы показывать скидки у дома, укажи город: отправь геолокацию кнопкой ниже, "
             "выбери город из списка или просто напиши его название сообщением.",
        reply_markup=rk)


async def _finish_onboarding(bot, uid, state, note):
    await state.clear()
    await bot.send_message(uid, note, reply_markup=ReplyKeyboardRemove())
    await show_main(bot, uid, state)


async def show_main(bot, uid, state=None):
    if state:
        await state.clear()
    role = role_of(uid)
    u = db.get_user(uid)
    if role == "owner":
        c = db.get_conn()
        n = c.execute("SELECT COUNT(*) c FROM owner_alerts WHERE acknowledged=0").fetchone()["c"]
        c.close()
        await _panel(bot, uid, "👨‍💼 Панель владельца.", kb.main_menu("owner", unread=n))
    elif role == "admin":
        await _panel(bot, uid, "🛡 Панель администратора.", kb.main_menu("admin"))
    elif role == "tester":
        await _panel(bot, uid, "🧾 Панель полевого тестировщика.", kb.main_menu("tester"))
    elif role == "operator":
        st = db.get_staff(uid)
        await _panel(bot, uid, "🎧 Панель оператора поддержки.", kb.main_menu("operator", on_shift=bool(st and st["on_shift"])))
    elif role == "accountant":
        await _panel(bot, uid, "💼 Панель бухгалтера.", kb.main_menu("accountant"))
    elif role == "sim":
        await _panel(bot, uid, "🎭 Меню симуляции: скидки приходят только из симулятора.", kb.main_menu("user"))
    else:
        muted = bool(u and (u["is_mute"] or u["is_muted"]))
        city = (u["city"] if u else "") or ""
        head = ("👋 Привет! Я слежу за скидками «Пятёрочки» и «Магнита» — бесплатно.\n"
                + (f"📍 Твой город: <b>{city}</b>\n" if city else "")
                + "Выбери раздел:")
        await _panel(bot, uid, head, kb.main_menu("user", muted=muted))


@router.message(CommandStart())
async def cmd_start(m: Message, state: FSMContext):
    uid = m.from_user.id
    db.upsert_user(uid, m.from_user.username or "", m.from_user.full_name or "")
    _free_activate(uid)
    parts = (m.text or "").split()
    if len(parts) > 1:
        mm = DEEP.match(parts[1])
        if mm:
            kind, val = mm.group(1), mm.group(2)
            c = db.get_conn()
            if kind == "ref":
                rid = int(val) if val.isdigit() else 0
                u0 = db.get_user(uid)
                if rid and rid != uid and u0 and not u0["ref_by"]:
                    c.execute("UPDATE users SET ref_by=? WHERE user_id=?", (rid, uid))
                    c.execute("INSERT OR IGNORE INTO referrals (referrer_id,referred_id,bonus_rub,created_at) VALUES(?,?,0,?)",
                              (rid, uid, db.now_ts()))
            else:
                c.execute("INSERT INTO post_clicks (post_id,user_id,clicked_at) VALUES(?,?,?)",
                          (int(val) if val.isdigit() else 0, uid, db.now_ts()))
            c.commit()
            c.close()
    u = db.get_user(uid)
    has_geo = bool(db.sget(f"ugeo:{uid}", ""))
    if role_of(uid) == "user" and not (u and u["city"]) and not has_geo:
        await show_onboarding(m.bot, uid, state)
    else:
        await show_main(m.bot, uid, state)


@router.message(F.location)
async def on_location(m: Message, state: FSMContext):
    uid = m.from_user.id
    _set_geo(uid, m.location.latitude, m.location.longitude)
    u = db.get_user(uid)
    await _finish_onboarding(m.bot, uid, state,
                             f"📍 Геолокация сохранена{', город: ' + u['city'] if u and u['city'] else ''}. "
                             f"Скидки рядом уже собираются.")


@router.message(StateFilter(fsm.Onboard.city), F.text == "🏙 Выбрать город из списка")
async def onb_list(m: Message, state: FSMContext):
    await m.answer("Выбери город — или напиши свой сообщением:", reply_markup=_cities_kb())


@router.message(StateFilter(fsm.Onboard.city), F.text == "⏭ Пропустить")
async def onb_skip_text(m: Message, state: FSMContext):
    await _finish_onboarding(m.bot, m.from_user.id, state,
                             "Ок, город можно указать позже кнопкой «📍 Мой город и гео».")


@router.message(StateFilter(fsm.Onboard.city), F.text)
async def onb_city_text(m: Message, state: FSMContext):
    city = _match_city(m.text)
    if not city:
        await m.answer("Не нашёл такой город в базе магазинов. Выбери из списка или отправь геолокацию:",
                       reply_markup=_cities_kb())
        return
    _set_city(m.from_user.id, city)
    await _finish_onboarding(m.bot, m.from_user.id, state, f"🏙 Город: {city}. Парсер скидок уже пошёл по нему.")


@router.callback_query(F.data == "onb:write")
async def onb_write(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Onboard.city)
    await cb.message.answer("✏️ Напиши название города сообщением.")
    await cb.answer()


@router.callback_query(F.data == "onb:skip")
async def onb_skip(cb: CallbackQuery, state: FSMContext):
    await _finish_onboarding(cb.bot, cb.from_user.id, state,
                             "Ок, город можно указать позже кнопкой «📍 Мой город и гео».")


@router.callback_query(F.data.startswith("onb:city:"))
async def onb_city(cb: CallbackQuery, state: FSMContext):
    city = cb.data.split(":", 2)[2]
    _set_city(cb.from_user.id, city)
    await _finish_onboarding(cb.bot, cb.from_user.id, state, f"🏙 Город: {city}. Парсер скидок уже пошёл по нему.")


@router.callback_query(F.data == "user:geo")
async def user_geo(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await show_onboarding(cb.bot, cb.from_user.id, state)