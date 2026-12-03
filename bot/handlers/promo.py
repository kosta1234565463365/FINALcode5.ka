# bot/handlers/promo.py v1.0 — промокод 12345 = 10 дней доступа обычного пользователя
from datetime import datetime
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from core import db, audit
from core import config as cfg
from bot import keyboards as kb
from bot.handlers.start import show_main, role_of

router = Router()

CODE = "12345"
DAYS = 10


def _grant(uid: int):
    """Выдать DAYS дней. Возвращает (ok, текст)."""
    u = db.get_user(uid)
    if not u:
        return False, "Сначала нажми /start"
    c = db.get_conn()
    used = c.execute("SELECT v FROM settings WHERE k=?", ("promo_used:" + CODE + ":" + str(uid),)).fetchone()
    if used:
        c.close()
        return False, "Этот промокод уже использован на твоём аккаунте."
    t = c.execute("SELECT id FROM tariffs ORDER BY price_rub LIMIT 1").fetchone()
    tid = t["id"] if t else None
    now = db.now_ts()
    base = max(u["active_until"] or 0, now)
    until = base + DAYS * 86400
    c.execute("UPDATE users SET active_until=?, tariff_id=COALESCE(tariff_id,?), role='user', blocked=0 WHERE user_id=?",
              (until, tid, uid))
    c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES(?,?)",
              ("promo_used:" + CODE + ":" + str(uid), str(now)))
    c.commit()
    c.close()
    db.audit(uid, "user", "promo_activated", "promo", CODE, after={"days": DAYS, "until": until})
    return True, datetime.fromtimestamp(until, cfg.MSK).strftime("%d.%m.%Y")


@router.callback_query(F.data == "user:promo")
async def promo_ask(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer("🎟 Введи промокод сообщением (например: 12345):",
                            reply_markup=kb.back("main:back"))
    await cb.answer()


@router.message(StateFilter(None), F.text.strip() == CODE)
async def promo_text(m: Message, state: FSMContext):
    uid = m.from_user.id
    if role_of(uid) != "user":
        await m.answer("Промокод доступен только обычным пользователям.")
        return
    ok, res = _grant(uid)
    if not ok:
        await m.answer("❌ " + res, reply_markup=kb.back("main:back"))
        return
    await m.answer(f"✅ Промокод принят! Доступ открыт на {DAYS} дней — до {res}.\n"
                   f"Выбери магазины и получай скидки.", reply_markup=kb.back("main:back"))
    await show_main(m.bot, uid, state)
