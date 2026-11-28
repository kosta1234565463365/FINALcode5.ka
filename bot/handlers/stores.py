# bot/handlers/stores.py v1.0 CANON — владелец+админ: сеть, пауза/снятие/удаление, будильники, сломанные, поиск
import asyncio
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, tasks, audit
from core import config as cfg
from bot import keyboards as kb, cards, fsm
from bot.handlers.start import role_of
from bot.handlers import filters as fl
from utils import geo

router = Router()
_CUR, _PENDING = {}, {}

def ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

def _renormalize(sid):
    c = db.get_conn(); subs = c.execute("SELECT COUNT(*) c FROM user_stores WHERE store_id=?", (sid,)).fetchone()["c"]; c.close()
    db.set_store_status(sid, "active" if subs else "expected", "system", None, "Перевёл: система (авторазвилка)")

async def _show_card(cb, s):
    _CUR[cb.from_user.id] = s["store_id"]
    txt = fl.banner(cb.from_user.id) + cards.store_card(s, geo.maps_url(s["address"], s["lon"], s["lat"]))
    await cb.message.edit_text(txt, reply_markup=kb.store_card_kb(s["status"], role_of(cb.from_user.id) == "owner"))

async def _show_card_msg(m, s):
    _CUR[m.from_user.id] = s["store_id"]
    await m.answer(cards.store_card(s, geo.maps_url(s["address"], s["lon"], s["lat"])),
                   reply_markup=kb.store_card_kb(s["status"], role_of(m.from_user.id) == "owner"))

@router.callback_query(F.data == "stores:main")
async def smain(cb: CallbackQuery):
    if not ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🏪 Выберите сеть:", reply_markup=kb.stores_menu_kb()); await cb.answer()

@router.callback_query(F.data.startswith("stores:net:"))
async def snet(cb: CallbackQuery, state: FSMContext):
    if not ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    net = cb.data.split(":")[2]
    if net != "5ka":
        await cb.message.edit_text("Раздел ещё в разработке.", reply_markup=kb.back("stores:main")); await cb.answer(); return
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🟣 Пятёрочка:", reply_markup=kb.stores_net_kb()); await cb.answer()

@router.callback_query(F.data == "stores:add")
async def sadd(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.StoreForm.link); await state.update_data(ctx="add")
    await cb.message.edit_text("📍 Пришлите ссылку на магазин с Яндекс.Карт:"); await cb.answer()

@router.callback_query(F.data == "stores:pause")
async def spause(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.StoreForm.link); await state.update_data(ctx="pause")
    await cb.message.edit_text("⏸ Пришлите ссылку на магазин для паузы:"); await cb.answer()

@router.callback_query(F.data == "stores:del")
async def sdel(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.StoreForm.link); await state.update_data(ctx="del")
    await cb.message.edit_text("🗑 Пришлите ссылку на магазин для удаления:"); await cb.answer()

@router.callback_query(F.data == "stores:search")
async def ssearch(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.StoreForm.link); await state.update_data(ctx="search")
    await cb.message.edit_text("🔍 Пришлите ссылку на магазин или код:"); await cb.answer()

@router.message(StateFilter(fsm.StoreForm.link))
async def link_in(m: Message, state: FSMContext):
    if role_of(m.from_user.id) not in ("owner", "admin", "tester"): return
    data = await state.get_data(); await state.clear()
    s = fl.find_store(m.text or "")
    if not s:
        await m.answer("Магазин не найден, пожалуйста попробуйте отправить еще раз.", reply_markup=kb.back("stores:net")); return
    ctx = data.get("ctx"); uid = m.from_user.id; role = role_of(uid)
    if ctx == "search":
        await _show_card_msg(m, s); return
    if ctx == "add":
        if s["status"] == "deleted":
            db.set_store_status(s["store_id"], "expected", role, uid, "повторное добавление в сеть")
        tasks.enqueue("add_store", {"store_id": s["store_id"]}, priority=tasks.P_ADD)
        audit.log(uid, "store_add_queued", "store", s["store_id"])
        await m.answer(f"Найден магазин:\n{s['address']}\n✅ Запущена проверка ответа и ценников: после первого успешного опроса магазин войдёт в общую сеть.")
        return
    if ctx in ("pause", "del"):
        if role == "owner":
            await m.answer(("⏸ Поставить магазин на паузу?" if ctx == "pause" else "🗑 Удалить магазин из сети?") + f"\n{s['address']}",
                           reply_markup=kb.confirm_kb(f"stores:cfmO:{s['store_id']}:{ctx}", "stores:no"))
        else:
            await state.set_state(fsm.StoreForm.code); await state.update_data(sid=s["store_id"], action=ctx)
            await m.answer("Введите пароль чтобы " + ("поставить магазин на паузу." if ctx == "pause" else "удалить магазин из сети.") +
                           " Напоминаем! если пароль будет неправильно введен 5 раз то доступ будет закрыт")
        return
    await m.answer(cards.store_card(s), reply_markup=kb.back("stores:net"))

@router.message(StateFilter(fsm.StoreForm.code))
async def code_in(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    sid, action = data["sid"], data["action"]
    res = db.check_code(m.from_user.id, (m.text or "").strip(), sid, action)
    audit.log(m.from_user.id, f"code_{res}", "store", sid)
    if res == "banned":
        await m.answer("🚫 Доступ закрыт: блокировка на 24 часа."); return
    if res == "fail":
        await m.answer("❌ Неверный пароль. Всего 5 попыток."); return
    _PENDING[(m.from_user.id, sid, action)] = True
    await m.bot.send_message(cfg.owner_id(),
        f"🛡 Админ {m.from_user.full_name} (@{m.from_user.username}) ввёл верный код на {action} магазина {sid}. Подтвердите действие.",
        reply_markup=kb.confirm_kb(f"stores:cfmA:{m.from_user.id}:{sid}:{action}", f"stores:noA:{m.from_user.id}:{sid}:{action}"))
    await m.answer("✅ Код принят. Действие выполнится после подтверждения Владельцем.")

@router.callback_query(F.data.startswith("stores:cfmO:"))
async def cfm_owner(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Не положено", show_alert=True); return
    p = cb.data.split(":"); await _do(cb, p[2], p[3], cb.from_user.id)

@router.callback_query(F.data.startswith("stores:cfmA:"))
async def cfm_admin(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Не положено", show_alert=True); return
    p = cb.data.split(":"); admin_id, sid, action = int(p[2]), p[3], p[4]
    if not _PENDING.pop((admin_id, sid, action), False):
        await cb.answer("Заявка не найдена или устарела", show_alert=True); return
    await _do(cb, sid, action, admin_id)

@router.callback_query(F.data.startswith("stores:no"))
async def cno(cb: CallbackQuery):
    p = cb.data.split(":")
    if p[1] == "noA": _PENDING.pop((int(p[2]), p[3], p[4]), None)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Отменено")

async def _do(cb, sid, action, actor_id):
    role = role_of(actor_id)
    if action == "pause":
        db.set_store_status(sid, "paused", role, actor_id, "пауза человеком")
        msg = "⏸ Магазин остановлен (пауза)."
    else:
        db.set_store_status(sid, "deleted", role, actor_id, "удаление из сети")
        msg = "🗑 Магазин удалён из сети."
    audit.log(actor_id, f"store_{action}", "store", sid)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer(msg, show_alert=True)
    if actor_id != cb.from_user.id:
        await cb.bot.send_message(actor_id, f"{msg}\n(подтверждено владельцем)")

@router.callback_query(F.data == "stores:unpause")
async def sunp(cb: CallbackQuery):
    rows = fl.narrow(cb.from_user.id, db.stores_by_status("paused"))
    if not rows:
        await cb.message.edit_text("Магазинов на паузе нет.", reply_markup=kb.back("stores:net")); await cb.answer(); return
    await cb.message.edit_text("▶️ Какой магазин снять с паузы?",
        reply_markup=kb._kb([(f"{r['store_id']} — {r['address']}", f"stores:unp:{r['store_id']}") for r in rows] + [("🔙 Назад", "stores:net")]))
    await cb.answer()

@router.callback_query(F.data.startswith("stores:unp:"))
async def sunpd(cb: CallbackQuery):
    sid = cb.data.split(":")[2]
    _renormalize(sid); audit.log(cb.from_user.id, "store_unpause", "store", sid)
    await cb.answer("▶️ Снят с паузы: система сама переведёт в Активный/Ожидающий", show_alert=True)

@router.callback_query(F.data == "stores:alarm")
async def salarm(cb: CallbackQuery):
    rows = fl.narrow(cb.from_user.id, db.stores_by_status("alarm"))
    txt = fl.banner(cb.from_user.id) + f"⏰ БУДИЛЬНИКИ: {len(rows)}\n" + "\n".join(
        f"{r['city']}, {r['store_id']} {r['address']} — в сети: {r['last_seen_at']}" for r in rows) or "пусто"
    await cb.message.edit_text(txt, reply_markup=kb._kb([(f"⏰ {r['store_id']}", f"stores:card:{r['store_id']}") for r in rows] + [("🔙 Назад", "stores:net")]))
    await cb.answer()

@router.callback_query(F.data == "stores:broken")
async def sbroken(cb: CallbackQuery):
    rows = fl.narrow(cb.from_user.id, db.stores_by_status("broken"))
    txt = fl.banner(cb.from_user.id) + f"💥 СЛОМАННЫЕ: {len(rows)}\n" + "\n".join(
        f"{r['city']}, {r['store_id']} {r['address']} — причина: {r['last_error'] or '—'}" for r in rows) or "пусто"
    await cb.message.edit_text(txt, reply_markup=kb._kb([(f"💥 {r['store_id']}", f"stores:card:{r['store_id']}") for r in rows] + [("🔙 Назад", "stores:net")]))
    await cb.answer()

@router.callback_query(F.data.startswith("stores:card:"))
async def scard(cb: CallbackQuery):
    s = db.get_store(cb.data.split(":")[2])
    if s: await _show_card(cb, s)
    await cb.answer()

@router.callback_query(F.data == "stores:hist")
async def shist(cb: CallbackQuery):
    sid = _CUR.get(cb.from_user.id)
    c = db.get_conn()
    rs = c.execute("SELECT * FROM store_status_history WHERE store_id=? ORDER BY id DESC LIMIT 10", (sid,)).fetchall(); c.close()
    txt = "📜 История статусов:\n" + "\n\n".join(cards.history_line(r["from_status"], r["to_status"], r["actor_type"] + (" " + str(r["actor_id"]) if r["actor_id"] else "")) for r in rs) or "пусто"
    await cb.message.answer(txt, reply_markup=kb.back("stores:net"))
    await cb.answer()

@router.callback_query(F.data == "stores:done")
async def sdone(cb: CallbackQuery):
    sid = _CUR.get(cb.from_user.id)
    if not sid: await cb.answer("Нет магазина", show_alert=True); return
    tasks.enqueue("ping", {"store_id": sid})
    m = await cb.message.answer("🔄 Авто-пинг магазина…")
    r = ""
    for _ in range(10):
        await asyncio.sleep(3)
        r = db.sget(f"ping:{sid}", "")
        if r: break
    db.sset(f"ping:{sid}", "")
    audit.log(cb.from_user.id, "store_processed", "store", sid, after={"answered": r == "1"})
    if r == "1":
        _renormalize(sid)
        await m.edit_text("✅ Магазин ответил: возвращён в обычный режим, система сама развилила статус.")
    else:
        await m.edit_text("❌ Связи всё ещё нет. Статус не изменён.")

@router.callback_query(F.data == "stores:pause:this")
async def spthis(cb: CallbackQuery, state: FSMContext):
    sid = _CUR.get(cb.from_user.id)
    if role_of(cb.from_user.id) == "owner":
        await cb.message.answer("⏸ Поставить на паузу?", reply_markup=kb.confirm_kb(f"stores:cfmO:{sid}:pause", "stores:no"))
    else:
        await state.set_state(fsm.StoreForm.code); await state.update_data(sid=sid, action="pause")
        await cb.message.answer("Введите пароль чтобы поставить магазин на паузу. Напоминаем! если пароль будет неправильно введен 5 раз то доступ будет закрыт")
    await cb.answer()

@router.callback_query(F.data == "stores:unpause:this")
async def sunthis(cb: CallbackQuery):
    _renormalize(_CUR.get(cb.from_user.id, "")); await cb.answer("▶️ Снят с паузы", show_alert=True)

@router.callback_query(F.data == "stores:del:this")
async def sdthis(cb: CallbackQuery, state: FSMContext):
    sid = _CUR.get(cb.from_user.id)
    if role_of(cb.from_user.id) == "owner":
        await cb.message.answer("🗑 Удалить магазин?", reply_markup=kb.confirm_kb(f"stores:cfmO:{sid}:del", "stores:no"))
    else:
        await state.set_state(fsm.StoreForm.code); await state.update_data(sid=sid, action="del")
        await cb.message.answer("Введите пароль чтобы удалить магазин из сети. Напоминаем! если пароль будет неправильно введен 5 раз то доступ будет закрыт")
    await cb.answer()

@router.callback_query(F.data == "stores:task")
async def stask(cb: CallbackQuery):
    sid = _CUR.get(cb.from_user.id)
    s = db.get_store(sid)
    c = db.get_conn()
    testers = c.execute("SELECT * FROM staff WHERE role='tester' AND is_active=1").fetchall(); c.close()
    if not testers:
        await cb.answer("Нет тестировщиков", show_alert=True); return
    _CUR[("task", cb.from_user.id)] = sid
    await cb.message.answer(f"👷 Кому назначить проверку?\n{s['address']}", reply_markup=kb.pick_staff_kb(testers, "stores:taskto"))
    await cb.answer()

@router.callback_query(F.data.startswith("stores:taskto:"))
async def staskto(cb: CallbackQuery, state: FSMContext):
    tid = int(cb.data.split(":")[2])
    sid = _CUR.get(("task", cb.from_user.id))
    await state.set_state(fsm.StoreForm.task_text); await state.update_data(sid=sid, tester=tid)
    s = db.get_store(sid)
    await cb.message.answer(f"Шаблон задания:\n«Проверь магазин {s['address']} {geo.maps_url(s['address'], s['lon'], s['lat'])}»\nОтправь свой текст или «-» для шаблона:")
    await cb.answer()

@router.message(StateFilter(fsm.StoreForm.task_text))
async def stasktxt(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    s = db.get_store(data["sid"])
    extra = "" if (m.text or "").strip() in ("-", "") else f"\n{m.text}"
    c = db.get_conn()
    c.execute("INSERT INTO tester_assignments (ticket_type,source_id,store_id,assigned_to,assigned_by,status,sla_deadline,created_at) VALUES('task',0,?,?,?,'open',?,?)",
              (data["sid"], data["tester"], m.from_user.id, db.now_ts() + cfg.SLA_H * 3600, db.now_ts()))
    c.commit(); c.close()
    await m.bot.send_message(data["tester"], f"У вас новое задание!\nмагазин: {s['city']} {s['address']}\nссылка на Яндекс карты: {geo.maps_url(s['address'], s['lon'], s['lat'])}{extra}")
    audit.log(m.from_user.id, "task_assigned", "store", data["sid"])
    await m.answer("✅ Задание отправлено тестировщику.", reply_markup=kb.back("stores:net"))
