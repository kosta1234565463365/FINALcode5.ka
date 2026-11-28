# bot/handlers/operator.py v1.0 CANON — роль «Оператор поддержки»: тикеты-карточки, round-robin, смена, архив, звёзды, шаблоны
from datetime import datetime
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup, StateFilter

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, cards, fsm
from bot.handlers.start import role_of
from bot.handlers import filters as fl

router = Router()
_CARD = {}

class C(StatesGroup):
    thr = State(); store = State(); radar = State(); comment = State()

def _ok(cb): return role_of(cb.from_user.id) in ("operator", "owner", "admin")

async def _card_text(tid):
    t = db.get_ticket(tid); u = db.get_user(t["user_id"])
    c = db.get_conn(); ms = c.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,)).fetchall(); c.close()
    return cards.ticket_card(t, u, [dict(m) for m in ms])

async def _send_card(bot, op_uid, tid):
    m = await bot.send_message(op_uid, await _card_text(tid), reply_markup=kb.ticket_kb(tid))
    _CARD[(op_uid, tid)] = m.message_id

async def _refresh(bot, op_uid, tid):
    mid = _CARD.get((op_uid, tid))
    try:
        if mid: await bot.edit_message_text(await _card_text(tid), chat_id=op_uid, message_id=mid, reply_markup=kb.ticket_kb(tid))
        else: await _send_card(bot, op_uid, tid)
    except Exception:
        await _send_card(bot, op_uid, tid)

async def dispatch_new(bot):
    """Round-robin неназначенных открытых тикетов между операторами на смене."""
    c = db.get_conn()
    free = c.execute("SELECT * FROM tickets WHERE status='open' AND assigned_to IS NULL ORDER BY id").fetchall()
    c.close()
    n = 0
    for t in free:
        op = db.assign_operator()
        if not op: break
        c = db.get_conn(); c.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (op, t["id"])); c.commit(); c.close()
        await _send_card(bot, op, t["id"])
        n += 1
    return n

def start_dispatch(bot):
    import asyncio
    async def loop():
        while True:
            try: await dispatch_new(bot)
            except Exception: pass
            await asyncio.sleep(15)
    return loop()

@router.callback_query(F.data == "op:shift")
async def shift(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    st = db.get_staff(cb.from_user.id)
    new = 0 if st["on_shift"] else 1
    c = db.get_conn()
    c.execute("UPDATE staff SET on_shift=?, comp_used=0, shift_start=? WHERE user_id=?", (new, db.now_ts(), cb.from_user.id))
    c.commit(); c.close()
    audit.log(cb.from_user.id, f"shift_{'on' if new else 'off'}", "staff", cb.from_user.id)
    if new:
        n = await dispatch_new(cb.bot)
        await cb.answer(f"🟢 Вы на смене. Накопленных тикетов распределено: {n}", show_alert=True)
    else:
        await cb.answer("🔴 Вы не на смене: новые обращения не приходят", show_alert=True)
    await cb.message.edit_reply_markup(reply_markup=kb.main_menu("operator", on_shift=bool(new)))

@router.callback_query(F.data == "op:open")
async def open_tickets(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    rs = c.execute("SELECT * FROM tickets WHERE status='open' AND assigned_to=? ORDER BY id", (cb.from_user.id,)).fetchall()
    c.close()
    await cb.message.answer(f"📥 Открытых обращений: {len(rs)}")
    for t in rs:
        await _send_card(cb.bot, cb.from_user.id, t["id"])
    if not rs: await cb.message.answer("Пусто. Хорошей смены!")
    await cb.answer()

@router.callback_query(F.data.startswith("op:reply:"))
async def reply_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Operator.reply); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("✍️ Введите текст ответа клиенту:"); await cb.answer()

@router.message(StateFilter(fsm.Operator.reply))
async def reply_text(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    tid = data["tid"]
    db.add_ticket_msg(tid, "operator", m.from_user.id, (m.text or "")[:cfg.TEXT_MAX])
    t = db.get_ticket(tid)
    audit.log(m.from_user.id, "ticket_reply", "ticket", tid)
    await _refresh(m.bot, m.from_user.id, tid)
    if t and t["user_id"]:
        await m.bot.send_message(t["user_id"], f"🎧 Ответ поддержки по обращению #{tid}:\n{m.text}")
    await m.answer("✅ Ответ дописан в карточку и отправлен клиенту.")

@router.callback_query(F.data.startswith("op:cfg:"))
async def cfg_menu(cb: CallbackQuery):
    tid = cb.data.split(":")[2]
    await cb.message.answer(f"⚙️ Настройки клиента (тикет #{tid}):",
        reply_markup=kb._kb([(f"🎚 Порог искателя", f"op:cfgthr:{tid}"), (f"🏪 Магазины", f"op:cfgstore:{tid}"),
                             (f"🎯 Радар", f"op:cfgradar:{tid}"), (f"📂 Категории", f"op:cfgcat:{tid}"),
                             ("🔙 Назад", f"op:back:{tid}")], 2))
    await cb.answer()

@router.callback_query(F.data.startswith("op:back:"))
async def cfg_back(cb: CallbackQuery):
    await _refresh(cb.bot, cb.from_user.id, int(cb.data.split(":")[2])); await cb.answer()

@router.callback_query(F.data.startswith("op:cfgthr:"))
async def cfg_thr(cb: CallbackQuery, state: FSMContext):
    await state.set_state(C.thr); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("Введите новый порог искателя (1–99):"); await cb.answer()

@router.message(StateFilter(C.thr))
async def cfg_thr_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    try: n = max(1, min(99, int(m.text.strip())))
    except ValueError: await m.answer("Нужно число"); return
    t = db.get_ticket(data["tid"]); u = db.get_user(t["user_id"])
    old = u["seeker_pct"] or u["threshold_pct"]
    db.set_user_field(t["user_id"], "seeker_pct", n)
    audit.log(m.from_user.id, "client_threshold", "user", t["user_id"], before={"pct": old}, after={"pct": n})
    await m.bot.send_message(t["user_id"], f"🎧 Поддержка изменила ваш порог скидок: {old}% → {n}%")
    await m.answer(f"✅ Порог клиента: {old}% → {n}%")

@router.callback_query(F.data.startswith("op:cfgstore:"))
async def cfg_store(cb: CallbackQuery, state: FSMContext):
    await state.set_state(C.store); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("Пришлите ссылку или код магазина, который нужно добавить клиенту:"); await cb.answer()

@router.message(StateFilter(C.store))
async def cfg_store_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    s = fl.find_store(m.text or "")
    if not s: await m.answer("Магазин не найден, попробуйте ещё раз."); return
    t = db.get_ticket(data["tid"])
    db.set_user_store(t["user_id"], s["store_id"])
    audit.log(m.from_user.id, "client_store_add", "user", t["user_id"], after={"store": s["store_id"]})
    await m.bot.send_message(t["user_id"], f"🎧 Поддержка добавила вам магазин: {s['address']}")
    await m.answer(f"✅ Клиенту добавлен магазин {s['address']}")

@router.callback_query(F.data.startswith("op:cfgradar:"))
async def cfg_radar(cb: CallbackQuery, state: FSMContext):
    await state.set_state(C.radar); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("Введите название товара для радара клиента:"); await cb.answer()

@router.message(StateFilter(C.radar))
async def cfg_radar_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    t = db.get_ticket(data["tid"])
    db.add_radar(t["user_id"], (m.text or "").strip())
    audit.log(m.from_user.id, "client_radar_add", "user", t["user_id"], after={"query": m.text})
    await m.bot.send_message(t["user_id"], f"🎧 Поддержка добавила в ваш радар: {m.text}")
    await m.answer("✅ Товар добавлен в радар клиента")

@router.callback_query(F.data.startswith("op:cfgcat:"))
async def cfg_cat(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2]); t = db.get_ticket(tid); u = db.get_user(t["user_id"])
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    on = [] if raw == ["!"] else raw
    names = [c.split(" ", 1)[1] for c in kb.CATS]
    await cb.message.answer("📂 Категории клиента (тап — вкл/выкл):",
        reply_markup=kb._kb([(f"{'✅' if n in on else '❌'} {c}", f"op:cat:{tid}:{i}") for i, (c, n) in enumerate(zip(kb.CATS, names))] +
                            [("🔙 Назад", f"op:back:{tid}")]))
    await cb.answer()

@router.callback_query(F.data.startswith("op:cat:"))
async def cfg_cat_toggle(cb: CallbackQuery):
    p = cb.data.split(":"); tid, i = int(p[2]), int(p[3])
    t = db.get_ticket(tid); u = db.get_user(t["user_id"])
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    if raw == ["!"]: raw = []
    name = [c.split(" ", 1)[1] for c in kb.CATS][i]
    if name in raw: raw.remove(name)
    else: raw.append(name)
    db.set_user_field(t["user_id"], "cats_on", ",".join(raw or ["!"]))
    audit.log(cb.from_user.id, "client_cats", "user", t["user_id"], after={"cats": ",".join(raw or ["!"])})
    await cb.answer(); await cfg_cat(cb)

@router.callback_query(F.data.startswith("op:comp:"))
async def comp(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    st = db.get_staff(cb.from_user.id)
    if st and st["comp_used"] >= cfg.COMP_PER_SHIFT:
        await cb.answer(f"Лимит: {cfg.COMP_PER_SHIFT} компенсации за смену", show_alert=True); return
    t = db.get_ticket(tid); u = db.get_user(t["user_id"])
    base = max(u["active_until"] or 0, db.now_ts())
    db.set_user_field(t["user_id"], "active_until", base + 3 * 86400)
    c = db.get_conn(); c.execute("UPDATE staff SET comp_used=comp_used+1 WHERE user_id=?", (cb.from_user.id,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "compensation_3d", "ticket", tid)
    db.add_alert(f"➕ Компенсация +3 дня: оператор {cb.from_user.full_name}, тикет #{tid}", "info")
    await cb.bot.send_message(t["user_id"], "🎁 Поддержка начислила вам +3 дня подписки бесплатно!")
    await cb.answer("✅ +3 дня начислено", show_alert=True)

@router.callback_query(F.data.startswith("op:close:"))
async def close(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    t = db.get_ticket(tid)
    db.close_ticket(tid, cb.from_user.id)
    audit.log(cb.from_user.id, "ticket_close", "ticket", tid)
    mid = _CARD.pop((cb.from_user.id, tid), None)
    if mid:
        try: await cb.bot.delete_message(cb.from_user.id, mid)
        except Exception: pass
    if t and t["user_id"]:
        await cb.bot.send_message(t["user_id"], f"Обращение #{tid} закрыто, хорошего дня!", reply_markup=kb.stars_kb(tid))
    await cb.answer("✅ Тикет закрыт и ушёл в архив")

@router.callback_query(F.data.startswith("op:rate:"))
async def rate(cb: CallbackQuery, state: FSMContext):
    p = cb.data.split(":"); tid, v = int(p[2]), int(p[3])
    t = db.get_ticket(tid)
    if not t or t["user_id"] != cb.from_user.id:
        await cb.answer(); return
    db.rate_ticket(tid, v)
    if v == 0:
        await cb.message.edit_reply_markup(reply_markup=None); await cb.answer("Пропущено"); return
    await state.set_state(C.comment); await state.update_data(tid=tid, v=v)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(f"⭐️ Спасибо за оценку {v}! Напишите комментарий или отправьте «-»:")
    await cb.answer()

@router.message(StateFilter(C.comment))
async def rate_comment(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    txt = "" if (m.text or "").strip() == "-" else (m.text or "")[:cfg.TEXT_MAX]
    db.rate_ticket(data["tid"], data["v"], txt)
    t = db.get_ticket(data["tid"])
    if t and t["assigned_to"]:
        await m.bot.send_message(t["assigned_to"], f"⭐️ {data['v']} — клиент оценил тикет #{data['tid']}")
    await m.answer("✅ Оценка сохранена. Спасибо!")

@router.callback_query(F.data == "op:archive")
async def archive(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Operator.search)
    await cb.message.answer("🗂 Поиск архива: отправьте #номер, @username или ID клиента:"); await cb.answer()

@router.message(StateFilter(fsm.Operator.search))
async def archive_search(m: Message, state: FSMContext):
    await state.clear()
    q = (m.text or "").strip().lstrip("#@")
    c = db.get_conn()
    if q.isdigit():
        rs = c.execute("SELECT * FROM tickets WHERE status='closed' AND (id=? OR user_id=?) ORDER BY id DESC LIMIT 10", (int(q), int(q))).fetchall()
    else:
        rs = c.execute("""SELECT t.* FROM tickets t JOIN users u ON u.user_id=t.user_id
            WHERE t.status='closed' AND u.username LIKE ? ORDER BY t.id DESC LIMIT 10""", (f"%{q}%",)).fetchall()
    c.close()
    if not rs: await m.answer("Ничего не найдено."); return
    await m.answer("🗂 Найдено:", reply_markup=kb._kb([(f"#{r['id']} от {datetime.fromtimestamp(r['created_at'], cfg.MSK).strftime('%d.%m')} ⭐{r['rating'] or '—'}", f"op:arch:{r['id']}") for r in rs]))

@router.callback_query(F.data.startswith("op:arch:"))
async def arch_open(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    await cb.message.answer(await _card_text(tid), reply_markup=kb.back("op:archive")); await cb.answer()

@router.callback_query(F.data == "op:templates")
async def templates(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM bot_texts WHERE template_key LIKE 'op_tpl_%' ORDER BY id").fetchall()
    c.close()
    btns = [(r["text"][:40], f"op:tpl:{r['id']}") for r in rs] + [("➕ Добавить шаблон", "op:tpladd"), ("🔙 Назад", "main:back")]
    await cb.message.edit_text("📖 Шаблоны ответов:", reply_markup=kb._kb(btns)); await cb.answer()

@router.callback_query(F.data == "op:tpladd")
async def tpl_add(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Operator.template)
    await cb.message.edit_text("Введите текст нового шаблона:"); await cb.answer()

@router.message(StateFilter(fsm.Operator.template))
async def tpl_save(m: Message, state: FSMContext):
    await state.clear()
    c = db.get_conn()
    c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES(?,?,0)", (f"op_tpl_{db.now_ts()}", (m.text or "")[:cfg.TEXT_MAX]))
    c.commit(); c.close()
    await m.answer("✅ Шаблон сохранён", reply_markup=kb.back("op:templates"))

@router.callback_query(F.data.startswith("op:tpl:"))
async def tpl_use(cb: CallbackQuery):
    c = db.get_conn()
    r = c.execute("SELECT * FROM bot_texts WHERE id=?", (int(cb.data.split(":")[2]),)).fetchone()
    free = c.execute("SELECT * FROM tickets WHERE status='open' AND assigned_to=? ORDER BY id", (cb.from_user.id,)).fetchall()
    c.close()
    if not free: await cb.answer("Нет открытых тикетов", show_alert=True); return
    _CARD[("tpl", cb.from_user.id)] = r["text"]
    await cb.message.answer("Какому тикету ответить шаблоном?",
        reply_markup=kb._kb([(f"#{t['id']}", f"op:tpluse:{r['id']}:{t['id']}") for t in free])); await cb.answer()

@router.callback_query(F.data.startswith("op:tpluse:"))
async def tpl_apply(cb: CallbackQuery):
    p = cb.data.split(":"); tid = int(p[3])
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (int(p[2]),)).fetchone(); c.close()
    db.add_ticket_msg(tid, "operator", cb.from_user.id, r["text"])
    t = db.get_ticket(tid)
    await _refresh(cb.bot, cb.from_user.id, tid)
    if t and t["user_id"]: await cb.bot.send_message(t["user_id"], f"🎧 Ответ поддержки по обращению #{tid}:\n{r['text']}")
    await cb.answer("✅ Шаблон отправлен")

@router.callback_query(F.data == "op:tariffs")
async def tariffs(cb: CallbackQuery):
    c = db.get_conn(); rs = c.execute("SELECT * FROM tariffs WHERE is_active=1 ORDER BY price_rub").fetchall(); c.close()
    txt = "📋 АКТУАЛЬНЫЕ ТАРИФЫ:\n" + "\n".join(
        f"{r['name']} — {r['price_rub']}₽ / {r['duration_days']} дн.\n   магазинов: {r['max_stores']} | радаров: {r['max_radars']}" for r in rs)
    await cb.message.edit_text(txt, reply_markup=kb.back("main:back")); await cb.answer()
