# bot/handlers/accountant.py v1.1 CANON — касса, чеки, возвраты, НПД, поиск, Excel + подтверждение оплат Владельцем
from datetime import datetime
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of
from utils.excel import payments_registry

router = Router()
SERVICE = "Доступ к информационному сервису"

def _ok(cb): return role_of(cb.from_user.id) in ("accountant", "owner")

def _month_ts():
    n = datetime.now(cfg.MSK); return int(datetime(n.year, n.month, 1, tzinfo=cfg.MSK).timestamp())

def _day_ts():
    n = datetime.now(cfg.MSK); return int(datetime(n.year, n.month, n.day, tzinfo=cfg.MSK).timestamp())

def _rate(): return float(db.sget("npd_rate", "0.04"))

def _sums():
    c = db.get_conn()
    d = c.execute("SELECT COALESCE(SUM(amount_rub),0) s, COUNT(*) c FROM payments WHERE status='paid' AND created_at>=?", (_day_ts(),)).fetchone()
    m = c.execute("SELECT COALESCE(SUM(amount_rub),0) s, COUNT(*) c FROM payments WHERE status='paid' AND created_at>=?", (_month_ts(),)).fetchone()
    rm = c.execute("SELECT COALESCE(SUM(amount_rub),0) s, COUNT(*) c FROM refunds WHERE status='done' AND created_at>=?", (_month_ts(),)).fetchone()
    ry = c.execute("SELECT COALESCE(SUM(amount_rub),0) s FROM payments WHERE status='paid' AND created_at>=?",
                   (int(datetime(datetime.now(cfg.MSK).year, 1, 1, tzinfo=cfg.MSK).timestamp()),)).fetchone()
    rfy = c.execute("SELECT COALESCE(SUM(amount_rub),0) s FROM refunds WHERE status='done' AND created_at>=?",
                    (int(datetime(datetime.now(cfg.MSK).year, 1, 1, tzinfo=cfg.MSK).timestamp()),)).fetchone()
    rec_ok = c.execute("SELECT COUNT(*) c FROM payments WHERE status='paid' AND receipt_url!=''").fetchone()["c"]
    rec_wait = c.execute("SELECT COUNT(*) c FROM payments WHERE status='paid' AND receipt_url=''").fetchone()["c"]
    c.close()
    return d, m, rm, ry, rfy, rec_ok, rec_wait

@router.callback_query(F.data == "acc:main")
async def amain(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    d, m, rm, ry, rfy, rec_ok, rec_wait = _sums()
    base = m["s"] - rm["s"]; year_base = ry["s"] - rfy["s"]
    now = datetime.now(cfg.MSK)
    pct = year_base / cfg.NPD_LIMIT * 100
    c = db.get_conn(); npend = c.execute("SELECT COUNT(*) c FROM payments WHERE status='pending'").fetchone()["c"]; c.close()
    txt = (f"💼 БУХГАЛТЕРИЯ И КАССА ({now.strftime('%B %Y')})\n━━━━━━━━━━━━━━━━━━━━\n"
           f"💰 Выручка за сегодня: {d['s']:,.0f} ₽ ({d['c']} оплат)\n"
           f"📅 Выручка за месяц: {m['s']:,.0f} ₽ ({m['c']} оплат)\n"
           f"↩️ Возвраты за месяц: {rm['c']} шт. ({rm['s']:,.0f} ₽)\n"
           f"✅ Чистая налоговая база: {base:,.0f} ₽\n🧾 Статус чеков:\n"
           f"• Пробито и отправлено клиентам: {rec_ok} шт. 🟢\n• Ожидают пробития / ручной проверки: {rec_wait} шт.\n"
           f"🏛 Налоги и лимиты (НПД {_rate()*100:.0f}%):\n"
           f"• Налог к уплате за {now.strftime('%B')}: {base * _rate():,.0f} ₽\n"
           f"• Накоплено с 1 января: {year_base:,.0f} ₽ / {cfg.NPD_LIMIT:,.0f} ₽ ({pct:.1f}%)")
    if pct >= cfg.NPD_WARN * 100 and db.sget("npd_warn_sent", "0") != "1":
        db.sset("npd_warn_sent", "1")
        db.add_alert(f"⚠️ Достигнуто {pct:.0f}% годового лимита самозанятого — пора открывать ИП", "critical", critical=1)
    btns = []
    if role_of(cb.from_user.id) == "owner":
        btns.append((f"💳 Подтвердить оплаты ({npend})", "acc:paylist"))
        btns.append(("📝 Дать задание Бухгалтеру", "acc:task"))
    btns += [("🧾 Чеки и «Мой налог»", "acc:receipts"), ("↩️ Возврат", "acc:refunds"),
             ("🏛 Налоги и Календарь", "acc:tax"), ("🔍 Поиск платежа", "acc:search"),
             ("📥 Реестр .xlsx", "acc:xlsx"), ("🔙 Назад", "main:back")]
    await cb.message.edit_text(txt, reply_markup=kb._kb(btns, 2)); await cb.answer()

@router.callback_query(F.data == "acc:paylist")
async def paylist(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner":
        await cb.answer("Подтверждает только Владелец", show_alert=True); return
    c = db.get_conn(); rs = c.execute("SELECT * FROM payments WHERE status='pending' ORDER BY id").fetchall(); c.close()
    if not rs:
        await cb.message.edit_text("💳 Оплат, ожидающих подтверждения, нет.", reply_markup=kb.back("acc:main"))
        await cb.answer(); return
    lines = ["💳 ОПЛАТЫ, ОЖИДАЮЩИЕ ПОДТВЕРЖДЕНИЯ:"]
    btns = []
    for r in rs:
        u = db.get_user(r["user_id"])
        when = datetime.fromtimestamp(r["created_at"], cfg.MSK).strftime("%d.%m %H:%M")
        lines.append(f"#{r['id']} | {when} | {r['amount_rub']} ₽ | @{u['username'] or u['user_id']}")
        btns += [(f"✅ Подтвердить #{r['id']}", f"acc:payok:{r['id']}"),
                 (f"❌ Отклонить #{r['id']}", f"acc:payno:{r['id']}")]
    btns.append(("🔙 Назад", "acc:main"))
    await cb.message.edit_text("\n".join(lines), reply_markup=kb._kb(btns, 1))
    await cb.answer()

@router.callback_query(F.data.startswith("acc:payok:"))
async def payok(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner":
        await cb.answer("Подтверждает только Владелец", show_alert=True); return
    pid = int(cb.data.split(":")[2])
    c = db.get_conn()
    p = c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    if not p or p["status"] != "pending":
        c.close(); await cb.answer("Платёж уже обработан", show_alert=True); return
    t = c.execute("SELECT * FROM tariffs WHERE id=?", (p["tariff_id"],)).fetchone()
    u = c.execute("SELECT * FROM users WHERE user_id=?", (p["user_id"],)).fetchone()
    base = max(u["active_until"] or 0, db.now_ts())
    new_until = base + t["duration_days"] * 86400
    c.execute("UPDATE payments SET status='paid', confirmed_by=?, confirmed_at=?, tariff_version=? WHERE id=?",
              (cb.from_user.id, db.now_ts(), t["version"], pid))
    c.execute("UPDATE users SET active_until=?, tariff_id=?, tariff_version=? WHERE user_id=?",
              (new_until, t["id"], t["version"], p["user_id"]))
    c.execute("INSERT INTO subscriptions (user_id,tariff_id,starts_at,ends_at,status,created_at,tariff_version) VALUES(?,?,?,?,'active',?,?)",
              (p["user_id"], t["id"], base, new_until, db.now_ts(), t["version"]))
    c.commit(); c.close()
    audit.log(cb.from_user.id, "payment_confirmed", "payment", pid)
    until_s = datetime.fromtimestamp(new_until, cfg.MSK).strftime("%d.%m.%Y")
    await cb.bot.send_message(p["user_id"], f"✅ Оплата подтверждена!\n💎 Подписка активна до {until_s}.\n🧾 Чек придёт следом.")
    await cb.answer("✅ Оплата подтверждена, подписка активирована", show_alert=True)
    await paylist(cb)

@router.callback_query(F.data.startswith("acc:payno:"))
async def payno(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner":
        await cb.answer("Только Владелец", show_alert=True); return
    pid = int(cb.data.split(":")[2])
    c = db.get_conn(); p = c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    c.execute("UPDATE payments SET status='rejected' WHERE id=?", (pid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "payment_rejected", "payment", pid)
    if p: await cb.bot.send_message(p["user_id"], "❌ Оплата не подтверждена. Свяжитесь с поддержкой (кнопка 🆘).")
    await cb.answer("❌ Отклонено", show_alert=True)
    await paylist(cb)

@router.callback_query(F.data == "acc:receipts")
async def arec(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM payments WHERE status='paid' AND receipt_url='' ORDER BY id").fetchall(); c.close()
    if not rs:
        await cb.message.edit_text("🧾 Очередь чеков пуста: всё пробито.", reply_markup=kb.back("acc:main")); await cb.answer(); return
    lines = ["🧾 Ожидают чека:"]
    for r in rs:
        when = datetime.fromtimestamp(r["created_at"], cfg.MSK).strftime("%d.%m %H:%M")
        lines.append(f"{when} | {r['amount_rub']} ₽ | {SERVICE}")
    await cb.message.edit_text("\n".join(lines),
        reply_markup=kb._kb([(f"✅ Чек сформирован #{r['id']}", f"acc:rcpt:{r['id']}") for r in rs] + [("🔙 Назад", "acc:main")]))
    await cb.answer()

@router.callback_query(F.data.startswith("acc:rcpt:"))
async def arcpt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Accountant.receipt); await state.update_data(pid=int(cb.data.split(":")[2]))
    await cb.message.answer("Вставьте ссылку на чек из «Мой налог» или отправьте «-» (чек пробит вручную):"); await cb.answer()

@router.message(StateFilter(fsm.Accountant.receipt))
async def arcpt_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    link = "" if (m.text or "").strip() == "-" else (m.text or "").strip()
    c = db.get_conn(); p = c.execute("SELECT * FROM payments WHERE id=?", (data["pid"],)).fetchone()
    c.execute("UPDATE payments SET receipt_url=? WHERE id=?", (link or "manual", data["pid"])); c.commit(); c.close()
    audit.log(m.from_user.id, "receipt_issued", "payment", data["pid"])
    if link and p: await m.bot.send_message(p["user_id"], f"🧾 Ваш чек на {p['amount_rub']} ₽: {link}")
    await m.answer("✅ Чек отмечен сформированным.", reply_markup=kb.back("acc:receipts"))

@router.callback_query(F.data == "acc:refunds")
async def aref(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM refunds WHERE status!='done' AND status!='rejected' ORDER BY id").fetchall(); c.close()
    btns = [(f"{'⏳' if r['status'] == 'await_owner' else '🟡'} #{r['id']} {r['refund_type']} {r['amount_rub']}₽", f"acc:ref:{r['id']}") for r in rs]
    btns += [("➕ Оформить новый возврат", "acc:refnew"), ("🔙 Назад", "acc:main")]
    await cb.message.edit_text("↩️ ВОЗВРАТЫ:", reply_markup=kb._kb(btns)); await cb.answer()

@router.callback_query(F.data == "acc:refnew")
async def arefnew(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Accountant.search); await state.update_data(ctx="refund")
    await cb.message.answer("🔍 Найдите платёж: @username, ID клиента, дата или номер чека:"); await cb.answer()

@router.callback_query(F.data == "acc:search")
async def asearch(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Accountant.search); await state.update_data(ctx="view")
    await cb.message.answer("🔍 Поиск платежа: @username, ID, дата (дд.мм) или ID платежа:"); await cb.answer()

@router.message(StateFilter(fsm.Accountant.search))
async def asearch_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    q = (m.text or "").strip().lstrip("@#")
    c = db.get_conn()
    if q.isdigit():
        rs = c.execute("SELECT * FROM payments WHERE id=? OR user_id=? ORDER BY id DESC LIMIT 5", (int(q), int(q))).fetchall()
    else:
        rs = c.execute("""SELECT p.* FROM payments p JOIN users u ON u.user_id=p.user_id WHERE u.username LIKE ? ORDER BY p.id DESC LIMIT 5""", (f"%{q}%",)).fetchall()
    c.close()
    if not rs: await m.answer("Ничего не найдено."); return
    for p in rs:
        u = db.get_user(p["user_id"])
        days = (db.now_ts() - p["created_at"]) // 86400
        c = db.get_conn(); deals = c.execute("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND sent=1", (p["user_id"],)).fetchone()["c"]; c.close()
        txt = (f"💳 Платёж #{p['id']}\nКлиент: {u['full_name'] or u['username']} (@{u['username']})\nДата: {datetime.fromtimestamp(p['created_at'], cfg.MSK).strftime('%d.%m.%Y %H:%M')}\n"
               f"Сумма: {p['amount_rub']} ₽ | Тариф #{p['tariff_id']} | Статус: {p['status']}\nЧек: {p['receipt_url'] or '—'}\n"
               f"Дней прошло: {days} | Скидок получено: {deals}")
        mk = kb._kb([(f"💸 Полный возврат", f"acc:rfull:{p['id']}"), (f"💸 Возврат дубля", f"acc:rdup:{p['id']}"), ("🔙 Назад", "acc:refunds")], 1) \
             if data.get("ctx") == "refund" else kb.back("acc:main")
        await m.answer(txt, reply_markup=mk)

@router.callback_query(F.data.startswith("acc:rfull:"))
async def rfull(cb: CallbackQuery):
    pid = int(cb.data.split(":")[2])
    c = db.get_conn(); p = c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    cur = c.execute("INSERT INTO refunds (payment_id,refund_type,amount_rub,initiated_by,status,created_at) VALUES(?,?,?,?,?,?)",
                    (pid, "full", p["amount_rub"], cb.from_user.id, "await_owner", db.now_ts())); rid = cur.lastrowid; c.commit(); c.close()
    audit.log(cb.from_user.id, "refund_init_full", "payment", pid)
    if role_of(cb.from_user.id) == "owner":
        await _approve(cb.bot, rid, cb.from_user.id)
        await cb.answer("✅ Полный возврат одобрен вами как Владельцем", show_alert=True)
    else:
        await cb.bot.send_message(cfg.owner_id(),
            f"↩️ Бухгалтер запросил ПОЛНЫЙ возврат #{rid} ({p['amount_rub']} ₽, платёж #{pid}). Подписка будет погашена. Одобрите:",
            reply_markup=kb.confirm_kb(f"acc:appr:{rid}", f"acc:rej:{rid}"))
        await cb.answer("Запрос отправлен Владельцу на одобрение", show_alert=True)

@router.callback_query(F.data.startswith("acc:rdup:"))
async def rdup(cb: CallbackQuery):
    pid = int(cb.data.split(":")[2])
    c = db.get_conn(); p = c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    cur = c.execute("INSERT INTO refunds (payment_id,refund_type,amount_rub,initiated_by,status,created_at) VALUES(?,?,?,?,?,?)",
                    (pid, "dup", p["amount_rub"], cb.from_user.id, "approved", db.now_ts())); rid = cur.lastrowid; c.commit(); c.close()
    audit.log(cb.from_user.id, "refund_init_dup", "payment", pid)
    await _execute(cb.bot, rid, cb.from_user.id)
    await cb.answer("✅ Возврат дубля выполнен: подписка НЕ погашена, лишний чек аннулирован", show_alert=True)

@router.callback_query(F.data.startswith("acc:appr:"))
async def appr(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Одобряет только Владелец", show_alert=True); return
    await _approve(cb.bot, int(cb.data.split(":")[2]), cb.from_user.id)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("✅ Одобрено")

@router.callback_query(F.data.startswith("acc:rej:"))
async def rej(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Только Владелец", show_alert=True); return
    rid = int(cb.data.split(":")[2])
    c = db.get_conn(); c.execute("UPDATE refunds SET status='rejected' WHERE id=?", (rid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "refund_rejected", "refund", rid)
    await cb.message.edit_reply_markup(reply_markup=None); await cb.answer("Отклонено")

async def _approve(bot, rid, owner_id):
    c = db.get_conn()
    c.execute("UPDATE refunds SET status='approved', approved_by=? WHERE id=?", (owner_id, rid)); c.commit()
    r = c.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone(); c.close()
    audit.log(owner_id, "refund_approved", "refund", rid)
    await bot.send_message(r["initiated_by"], f"✅ Владелец одобрил возврат #{rid}. Выполните:",
                           reply_markup=kb._kb([(f"✅ Возврат выполнен", f"acc:exec:{rid}")]))

@router.callback_query(F.data.startswith("acc:exec:"))
async def aexec(cb: CallbackQuery):
    await _execute(cb.bot, int(cb.data.split(":")[2]), cb.from_user.id)
    await cb.answer("✅ Возврат выполнен", show_alert=True)

async def _execute(bot, rid, by):
    c = db.get_conn(); r = c.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
    p = c.execute("SELECT * FROM payments WHERE id=?", (r["payment_id"],)).fetchone()
    c.execute("UPDATE refunds SET status='done', executed_by=? WHERE id=?", (by, rid))
    c.execute("UPDATE payments SET status='refunded' WHERE id=?", (p["id"],))
    if r["refund_type"] == "full":
        c.execute("UPDATE users SET active_until=0 WHERE user_id=?", (p["user_id"],))
        ref = c.execute("SELECT * FROM referrals WHERE referred_id=? AND bonus_granted_at IS NOT NULL AND bonus_revoked_at IS NULL", (p["user_id"],)).fetchone()
        if ref:
            c.execute("UPDATE referrals SET bonus_revoked_at=? WHERE id=?", (db.now_ts(), ref["id"]))
            c.execute("INSERT INTO balance_ledger (user_id,amount,op_type,ref_id,description,ts) VALUES(?,?,?,?,?,?)",
                      (ref["referrer_id"], -ref["bonus_rub"], "ref_refund", ref["id"], "списан бонус за возврат друга", db.now_ts()))
    c.commit(); c.close()
    audit.log(by, f"refund_exec_{r['refund_type']}", "payment", p["id"])
    if r["refund_type"] == "full":
        await bot.send_message(by, f"⚠️ Задача: аннулировать чек платежа #{p['id']} в «Мой налог».",
                               reply_markup=kb._kb([(f"✅ Чек аннулирован", f"acc:annul:{rid}")]))
        await bot.send_message(p["user_id"], "↩️ Возврат выполнен. Подписка отключена.")
    else:
        await bot.send_message(p["user_id"], "↩️ Возврат дубля выполнен. Подписка остаётся активной.")

@router.callback_query(F.data.startswith("acc:annul:"))
async def annul(cb: CallbackQuery):
    rid = int(cb.data.split(":")[2])
    c = db.get_conn(); c.execute("UPDATE refunds SET reason=COALESCE(reason,'')||' чек аннулирован' WHERE id=?", (rid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "receipt_annulled", "refund", rid)
    await cb.message.edit_reply_markup(reply_markup=None); await cb.answer("✅ Отмечено")

@router.callback_query(F.data == "acc:tax")
async def atax(cb: CallbackQuery):
    d, m, rm, ry, rfy, rec_ok, rec_wait = _sums()
    base = m["s"] - rm["s"]; year_base = ry["s"] - rfy["s"]
    now = datetime.now(cfg.MSK)
    key = f"npd_paid_{now.year}_{now.month}"
    txt = (f"🏛 НАЛОГИ И КАЛЕНДАРЬ\nСтавка: НПД {_rate()*100:.0f}%\nБаза месяца: {base:,.0f} ₽ → налог {base * _rate():,.0f} ₽\n"
           f"Год: {year_base:,.0f} / {cfg.NPD_LIMIT:,.0f} ₽ ({year_base / cfg.NPD_LIMIT * 100:.1f}%)\n"
           f"Срок уплаты за {now.strftime('%B')}: до 28 числа следующего месяца\n"
           f"Статус: {'✅ оплачено' if db.sget(key) == '1' else '⏳ не оплачено'}")
    if now.day == cfg.NPD_REMIND_DAY and db.sget(key) != "1":
        txt += f"\n🔔 Сегодня 12-е: налог за прошлый месяц {base * _rate():,.0f} ₽"
    await cb.message.edit_text(txt, reply_markup=kb._kb([
        (f"🔁 Ставка: {_rate()*100:.0f}% → {6 if _rate() == 0.04 else 4}%", "acc:ratetog"),
        ("✅ Налог за месяц оплачен", "acc:npdpaid"), ("🔙 Назад", "acc:main")], 1))
    await cb.answer()

@router.callback_query(F.data == "acc:ratetog")
async def ratetog(cb: CallbackQuery):
    db.sset("npd_rate", "0.06" if _rate() == 0.04 else "0.04")
    audit.log(cb.from_user.id, "npd_rate_toggle", "settings", "npd_rate")
    await cb.answer("Ставка переключена"); await atax(cb)

@router.callback_query(F.data == "acc:npdpaid")
async def npdpaid(cb: CallbackQuery):
    now = datetime.now(cfg.MSK)
    db.sset(f"npd_paid_{now.year}_{now.month}", "1")
    audit.log(cb.from_user.id, "npd_paid", "tax", now.strftime("%Y-%m"))
    await cb.answer("✅ Отмечено оплаченным", show_alert=True); await atax(cb)

@router.callback_query(F.data == "acc:xlsx")
async def axlsx(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("""SELECT p.created_at, p.id, u.username, t.name, p.amount_rub,
            CASE WHEN p.receipt_url='' THEN 'ожидает' ELSE 'пробит' END, p.receipt_url,
            COALESCE((SELECT r.status FROM refunds r WHERE r.payment_id=p.id ORDER BY r.id DESC LIMIT 1),'—'),
            p.amount_rub * ? FROM payments p LEFT JOIN users u ON u.user_id=p.user_id LEFT JOIN tariffs t ON t.id=p.tariff_id
            ORDER BY p.id""", (_rate(),)).fetchall()
    c.close()
    rows = [(datetime.fromtimestamp(r[0], cfg.MSK).strftime("%d.%m.%Y %H:%M"), r[1], r[2], r[3], r[4], r[5], r[6], r[7], round(r[8], 2)) for r in rs]
    from aiogram.types import BufferedInputFile
    buf = payments_registry(rows)
    await cb.message.answer_document(BufferedInputFile(buf.getvalue(), filename="reestr.xlsx"), caption="📥 Реестр для налоговой")
    await cb.answer()

@router.callback_query(F.data == "acc:task")
async def atask(cb: CallbackQuery, state: FSMContext):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Только Владелец", show_alert=True); return
    await state.set_state(fsm.Accountant.task)
    await cb.message.answer("Введите срочное задание бухгалтеру:"); await cb.answer()

@router.message(StateFilter(fsm.Accountant.task))
async def atask_val(m: Message, state: FSMContext):
    await state.clear()
    c = db.get_conn(); accs = c.execute("SELECT user_id FROM staff WHERE role='accountant' AND is_active=1").fetchall(); c.close()
    for a in accs: await m.bot.send_message(a["user_id"], f"📝 Срочное задание от Владельца:\n{m.text}")
    audit.log(m.from_user.id, "accountant_task", "staff", "all")
    await m.answer("✅ Отправлено бухгалтерам.", reply_markup=kb.back("acc:main"))
