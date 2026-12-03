# bot/handlers/start.py v2.1 — /start всегда в главное меню, тарифы через «Моя подписка», промокод
import re
from datetime import datetime
from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from core import db
from core import config as cfg
from bot import keyboards as kb
from bot import fsm

router = Router()
CITIES = ["Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург", "Казань", "Нижний Новгород"]
DEEP = re.compile(r"^(ref|post)_([A-Za-z0-9_-]{1,64})$")
PAY_TEXT = ("💳 Оплата (ручной режим):\nСумма: <b>{sum} ₽</b>\nПереведи по СБП / на карту: +7 900 000-00-00 (владелец)\n"
            "В комментарии укажи свой ID: <code>{uid}</code>\nПлатёж встал в очередь — подтверждает только владелец.\n"
            "📬 Чек и доступ придут сразу после подтверждения.")


def _seed_tariffs():
    c = db.get_conn()
    if not c.execute("SELECT COUNT(*) c FROM tariffs").fetchone()["c"]:
        now = db.now_ts()
        for name, price, days, ms, mr in (("🥉 Базовый", 299, 30, 15, 5),
                                          ("🔥 Хит 3 мес.", 799, 90, 50, 10),
                                          ("👑 Год безлимит", 2499, 365, 9999, 9999)):
            c.execute("""INSERT INTO tariffs (name,price_rub,duration_days,max_stores,max_radars,is_active,version,created_at)
                         VALUES(?,?,?,?,?,1,1,?)""", (name, price, days, ms, mr, now))
        c.commit()
    c.close()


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
        active = bool(u and (u["active_until"] or 0) > db.now_ts())
        if active:
            head = "👋 Привет! Я слежу за скидками «Пятёрочки».\nВыбери раздел:"
        else:
            head = ("👋 Привет! Я слежу за скидками «Пятёрочки».\n"
                    "Доступ пока не активен: нажми 💎 Моя подписка или введи промокод сообщением.\n"
                    "Магазины можно выбрать уже сейчас — 🏪 Выбрать магазины.")
        await _panel(bot, uid, head, kb.main_menu("user", muted=muted))


def _tariffs_kb():
    c = db.get_conn()
    rows = c.execute("SELECT * FROM tariffs WHERE is_active=1 ORDER BY price_rub").fetchall()
    c.close()
    btns = [(f"{r['name']} — {r['price_rub']}₽ / {r['duration_days']} дн.", f"onb:tar:{r['id']}") for r in rows] or \
           [("😕 Тарифы скоро появятся", "onb:noop")]
    btns += [("🎟 У меня есть промокод", "onb:promo"), ("🔙 В меню", "main:back")]
    return kb._kb(btns)


async def _buy(bot, uid, tid):
    c = db.get_conn()
    t = c.execute("SELECT * FROM tariffs WHERE id=?", (tid,)).fetchone()
    c.close()
    if not t:
        return
    u = db.get_user(uid)
    amount = t["price_rub"]
    c = db.get_conn()
    first = not c.execute("SELECT COUNT(*) c FROM payments WHERE user_id=? AND status!='refunded'", (uid,)).fetchone()["c"]
    if first and u and u["ref_by"]:
        amount = round(amount * (1 - cfg.REF_DISCOUNT))
    cur = c.execute("INSERT INTO payments (user_id,tariff_id,amount_rub,payment_method,status,created_at) VALUES(?,?,?,'manual','pending',?)",
                    (uid, tid, amount, db.now_ts()))
    pid = cur.lastrowid
    c.commit()
    c.close()
    await bot.send_message(uid, PAY_TEXT.format(sum=amount, uid=uid),
                           reply_markup=kb._kb([("✅ Я оплатил", f"pay:done:{pid}"), ("🔙 В меню", "main:back")]))


@router.message(CommandStart())
async def cmd_start(m: Message, state: FSMContext):
    uid = m.from_user.id
    db.upsert_user(uid, m.from_user.username or "", m.from_user.full_name or "")
    _seed_tariffs()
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
                    c.execute("INSERT OR IGNORE INTO referrals (referrer_id,referred_id,bonus_rub,created_at) VALUES(?,?,30,?)",
                              (rid, uid, db.now_ts()))
            else:
                c.execute("INSERT INTO post_clicks (post_id,user_id,clicked_at) VALUES(?,?,?)",
                          (int(val) if val.isdigit() else 0, uid, db.now_ts()))
            c.commit()
            c.close()
    await show_main(m.bot, uid, state)


@router.callback_query(F.data == "onb:promo")
async def onb_promo(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer("🎟 Введи промокод сообщением (например: 12345):", reply_markup=kb.back("main:back"))
    await cb.answer()


@router.callback_query(F.data.startswith("onb:city:"))
async def onb_city(cb: CallbackQuery, state: FSMContext):
    city = cb.data.split(":", 2)[2]
    db.set_user_field(cb.from_user.id, "city", city)
    await state.clear()
    await cb.answer("Город: " + city, show_alert=True)
    await show_main(cb.bot, cb.from_user.id, state)


@router.callback_query(F.data.startswith("onb:tar:"))
async def onb_tar(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await _buy(cb.bot, cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer()


@router.callback_query(F.data == "onb:noop")
async def noop(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("pay:done:"))
async def pay_done(cb: CallbackQuery):
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("⏳ Оплата в очереди: владелец подтвердит, после этого придут чек и доступ.", show_alert=True)
