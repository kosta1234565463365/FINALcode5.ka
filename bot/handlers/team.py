# bot/handlers/team.py v1.1 CANON — контроль команды: тестировщики/операторы/админы/бухгалтеры
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, cards
from bot.handlers.start import role_of
from bot.handlers import filters as fl
from utils import geo

router = Router()
_DEALS = {}

class T(StatesGroup):
    link = State(); task = State()

def _staff(role=None):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM staff WHERE is_active=1 AND (? IS NULL OR role=?) ORDER BY full_name", (role, role)).fetchall()
    c.close(); return rs

@router.callback_query(F.data == "team:main")
async def tmain(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    tested = c.execute("SELECT COUNT(*) c FROM tester_sessions WHERE finalized=1").fetchone()["c"]
    closed = c.execute("SELECT COUNT(*) c FROM tickets WHERE status='closed'").fetchone()["c"]
    c.close()
    await cb.message.edit_text(f"👥 КОНТРОЛЬ КОМАНДЫ\n🏪 Протестировано магазинов: {tested}\n🎫 Закрыто обращений: {closed}\n\nВыберите отдел:",
                               reply_markup=kb.team_kb()); await cb.answer()

@router.callback_query(F.data == "team:testers")
async def ttest(cb: CallbackQuery):
    await cb.message.edit_text("🧪 Тестировщики:", reply_markup=kb.testers_kb()); await cb.answer()

@router.callback_query(F.data == "team:assign_deal")
async def tdeal(cb: CallbackQuery, state: FSMContext):
    await state.set_state(T.link)
    await cb.message.edit_text("Пришлите ссылку на магазин с Яндекс.Карт или введите его электронный номер:"); await cb.answer()

@router.message(StateFilter(T.link))
async def tlink(m: Message, state: FSMContext):
    await state.clear()
    s = fl.find_store(m.text or "")
    if not s: await m.answer("Магазин не найден, пожалуйста попробуйте отправить еще раз."); return
    c = db.get_conn()
    rows = c.execute("SELECT d.*, pr.name, pr.img_url FROM deals d JOIN products pr ON pr.plu=d.plu WHERE d.store_id=? AND d.status='active'", (s["store_id"],)).fetchall()
    c.close()
    _DEALS[m.from_user.id] = [dict(r) for r in rows]
    if not rows: await m.answer("В магазине нет активных скидок."); return
    txt = f"🏪 {s['address']} — скидки:\n" + "\n".join(f"{i}. {r['name']} — {r['price']:.0f} ₽" for i, r in enumerate(rows, 1))
    await m.answer(txt, reply_markup=kb.nums_kb(list(range(1, len(rows) + 1)), prefix="team:dealnum"))

@router.callback_query(F.data.startswith("team:dealnum:"))
async def tdealnum(cb: CallbackQuery):
    n = int(cb.data.split(":")[2]); rows = _DEALS.get(cb.from_user.id) or []
    if not (1 <= n <= len(rows)): await cb.answer(); return
    r = rows[n - 1]
    pct = round((1 - r["price"] / r["regular"]) * 100) if r["regular"] else 0
    text = cards.deal_real(r["name"], r["price"], r["regular"], pct, r["stock"], "", r["plu"])
    mk = kb._kb([("🎯 Назначить эту скидку", f"team:dealgo:{n}"), ("🔙 Назад", "team:testers")])
    if r["img_url"]: await cb.message.answer_photo(r["img_url"], caption=text, reply_markup=mk)
    else: await cb.message.answer(text, reply_markup=mk)
    await cb.answer()

@router.callback_query(F.data.startswith("team:dealgo:"))
async def tdealgo(cb: CallbackQuery):
    _DEALS[("n", cb.from_user.id)] = int(cb.data.split(":")[2])
    await cb.message.answer("Кому назначить?", reply_markup=kb.pick_staff_kb(_staff("tester"), "team:dealto")); await cb.answer()

@router.callback_query(F.data.startswith("team:dealto:"))
async def tdealto(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2]); n = _DEALS.get(("n", cb.from_user.id), 1)
    rows = _DEALS.get(cb.from_user.id) or []
    if not (1 <= n <= len(rows)): await cb.answer(); return
    r = rows[n - 1]
    s = db.get_store(r["store_id"])
    c = db.get_conn()
    c.execute("INSERT INTO tester_assignments (ticket_type,source_id,store_id,assigned_to,assigned_by,status,sla_deadline,created_at) VALUES('deal',?,?,?,?,'open',?,?)",
              (r["plu"], r["store_id"], tid, cb.from_user.id, db.now_ts() + cfg.SLA_H * 3600, db.now_ts()))
    c.commit(); c.close()
    await cb.bot.send_message(tid, f"У вас новое задание!\nмагазин: {s['city']} {s['address']}\nссылка на Яндекс карты: {geo.maps_url(s['address'], s['lon'], s['lat'])}\nтовар: {r['name']}")
    audit.log(cb.from_user.id, "deal_assigned", "store", r["store_id"])
    await cb.answer("✅ Назначено", show_alert=True)

@router.callback_query(F.data == "team:assign_err")
async def terr(cb: CallbackQuery):
    rows = db.list_errors("user", "open")
    if not rows: await cb.answer("Нет открытых обращений", show_alert=True); return
    await cb.message.answer("📨 Обращения пользователей:",
        reply_markup=kb._kb([(f"#{r['id']} {r['name'] or r['plu']} @ {r['store_id']}", f"team:errpick:{r['id']}") for r in rows] + [("🔙 Назад", "team:testers")]))
    await cb.answer()

@router.callback_query(F.data.startswith("team:errpick:"))
async def terrpick(cb: CallbackQuery):
    eid = cb.data.split(":")[2]
    await cb.message.answer("Кому назначить?", reply_markup=kb.pick_staff_kb(_staff("tester"), f"team:errto:{eid}")); await cb.answer()

@router.callback_query(F.data.startswith("team:errto:"))
async def terrto(cb: CallbackQuery):
    p = cb.data.split(":"); eid, tid = int(p[2]), int(p[3])
    db.assign_error(eid, tid)
    c = db.get_conn()
    e = c.execute("SELECT * FROM user_errors WHERE id=?", (eid,)).fetchone()
    c.execute("INSERT INTO tester_assignments (ticket_type,source_id,store_id,assigned_to,assigned_by,status,sla_deadline,created_at) VALUES('error',?,?,?,?,'open',?,?)",
              (eid, e["store_id"], tid, cb.from_user.id, db.now_ts() + cfg.SLA_H * 3600, db.now_ts()))
    c.commit(); c.close()
    s = db.get_store(e["store_id"]) if e["store_id"] else None
    await cb.bot.send_message(tid, f"У вас новое задание!\nмагазин: {s['city'] + ' ' + s['address'] if s else '—'}\nссылка на Яндекс карты: {geo.maps_url(s['address'], s['lon'], s['lat']) if s else ''}\nтовар: {e['name']}\nжалоба: {e['text']}")
    audit.log(cb.from_user.id, "error_assigned", "error", eid)
    await cb.answer("✅ Назначено", show_alert=True)

@router.callback_query(F.data == "team:assign_task")
async def ttask(cb: CallbackQuery):
    await cb.message.answer("Кому?", reply_markup=kb.pick_staff_kb(_staff(), "team:taskto")); await cb.answer()

@router.callback_query(F.data.startswith("team:taskto:"))
async def ttaskto(cb: CallbackQuery, state: FSMContext):
    tid = int(cb.data.split(":")[2]); st = db.get_staff(tid)
    await state.set_state(T.task); await state.update_data(tid=tid)
    await cb.message.answer(f"Введите задание для сотрудника {st['full_name']} ({st['role']}):"); await cb.answer()

@router.message(StateFilter(T.task))
async def ttasktxt(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    if data.get("tid"):
        await m.bot.send_message(data["tid"], f"📝 Задание от {m.from_user.full_name}:\n{m.text}")
        audit.log(m.from_user.id, "task_sent", "staff", data["tid"])
    else:
        c = db.get_conn()
        accs = c.execute("SELECT user_id FROM staff WHERE role='accountant' AND is_active=1").fetchall(); c.close()
        for a in accs:
            await m.bot.send_message(a["user_id"], f"📝 Срочное задание от Владельца:\n{m.text}")
        audit.log(m.from_user.id, "task_sent_accountants", "staff", "all")
    await m.answer("✅ Отправлено.", reply_markup=kb.back("team:main"))

@router.callback_query(F.data == "team:ops")
async def tops(cb: CallbackQuery):
    c = db.get_conn(); h = db.now_ts() - 3600
    inc = c.execute("SELECT COUNT(*) c FROM tickets WHERE created_at>=?", (h,)).fetchone()["c"]
    clo = c.execute("SELECT COUNT(*) c FROM tickets WHERE status='closed' AND closed_at>=?", (h,)).fetchone()["c"]
    avg = c.execute("SELECT AVG(first_reply_at-created_at) a FROM tickets WHERE first_reply_at IS NOT NULL").fetchone()["a"] or 0
    c.close()
    await cb.message.answer(f"🎧 За час: поступило {inc} | закрыто {clo}\n⏱ Среднее время реакции: {avg / 60:.1f} мин",
        reply_markup=kb._kb([("🗂 Архив обращений", "team:opsarch"), ("⭐️ Оценки пользователей", "team:opsrate"), ("🔙 Назад", "team:main")]))
    await cb.answer()

@router.callback_query(F.data == "team:opsarch")
async def topsarch(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM tickets WHERE status='closed' AND closed_at>=? ORDER BY id DESC LIMIT 20", (db.now_ts() - 5 * 86400,)).fetchall()
    c.close()
    await cb.message.answer("🗂 Архив за 5 дней:",
        reply_markup=kb._kb([(f"#{r['id']} от {r['user_id']} ⭐{r['rating'] or '—'}", f"team:opstik:{r['id']}") for r in rs] + [("🔙 Назад", "team:ops")]))
    await cb.answer()

@router.callback_query(F.data.startswith("team:opstik:"))
async def topstik(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2]); t = db.get_ticket(tid)
    c = db.get_conn(); ms = c.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,)).fetchall(); c.close()
    u = db.get_user(t["user_id"])
    await cb.message.answer(cards.ticket_card(t, u, [dict(m) for m in ms]) + f"\n⭐ Оценка: {t['rating'] or '—'} {t['rating_comment'] or ''}",
                            reply_markup=kb.back("team:opsarch"))
    await cb.answer()

@router.callback_query(F.data == "team:opsrate")
async def topsrate(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("""SELECT s.full_name, AVG(t.rating) r, COUNT(*) c FROM tickets t JOIN staff s ON s.user_id=t.assigned_to
        WHERE t.rating>0 GROUP BY t.assigned_to ORDER BY r DESC""").fetchall(); c.close()
    await cb.message.answer("⭐ Оценки:\n" + "\n".join(f"{r['full_name']}: {r['r']:.2f} ({r['c']})" for r in rs) or "пусто",
                            reply_markup=kb.back("team:ops")); await cb.answer()

@router.callback_query(F.data == "team:admins")
async def tadms(cb: CallbackQuery):
    from core.audit import history
    rows = [r for r in history(None, 60) if r["actor_role"] == "admin"]
    c = db.get_conn(); bans = c.execute("SELECT COUNT(*) c FROM code_bans").fetchone()["c"]; c.close()
    await cb.message.answer("🛡 Администраторы:\n" + "\n".join(f"{r['ts']} | {r['actor_name']} | {r['action']}" for r in rows) + f"\n🚫 Блокировок кодов: {bans}",
                            reply_markup=kb.back("team:main")); await cb.answer()

@router.callback_query(F.data == "team:accs")
async def taccs(cb: CallbackQuery):
    c = db.get_conn()
    wait = c.execute("SELECT COUNT(*) c FROM payments WHERE status='pending'").fetchone()["c"]
    refs = c.execute("SELECT COUNT(*) c FROM refunds WHERE status='open'").fetchone()["c"]; c.close()
    await cb.message.answer(f"💼 Бухгалтеры: чеков в очереди {wait} | возвратов открытых {refs}",
                            reply_markup=kb._kb([("📝 Дать задание Бухгалтеру", "team:acctask"), ("🔙 Назад", "team:main")])); await cb.answer()

@router.callback_query(F.data == "team:acctask")
async def tacctask(cb: CallbackQuery, state: FSMContext):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Только Владелец", show_alert=True); return
    await state.set_state(T.task); await state.update_data(tid=0)
    await cb.message.edit_text("Введите задание для бухгалтера:"); await cb.answer()
