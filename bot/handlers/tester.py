# bot/handlers/tester.py v1.0 CANON — роль «Полевой тестировщик»: задания / свободное тестирование / статистика
from datetime import datetime
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from core import db
from core import config as cfg
from bot import keyboards as kb, cards
from bot.handlers.start import role_of
from bot.handlers import testing as TST
from utils import geo

router = Router()

def _ok(cb): return role_of(cb.from_user.id) in ("tester", "owner", "admin")

@router.callback_query(F.data == "tester:start")
async def tstart(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text("🧾 Начать тестирование:", reply_markup=kb.tester_start_kb()); await cb.answer()

@router.callback_query(F.data == "tester:free")
async def tfree(cb: CallbackQuery):
    await TST.gmain(cb)  # свободное тестирование = общий раздел «Тестирование»

@router.callback_query(F.data == "tester:tasks")
async def ttasks(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    rows = c.execute("""SELECT a.*, s.address, s.city FROM tester_assignments a
        LEFT JOIN stores s ON s.store_id=a.store_id
        WHERE a.assigned_to=? AND a.status='open' ORDER BY a.store_id, a.id""", (cb.from_user.id,)).fetchall()
    c.close()
    if not rows:
        await cb.message.edit_text("📋 Моих заданий сейчас нет.", reply_markup=kb.back("tester:start")); await cb.answer(); return
    lines, btns = ["📋 МОИ ЗАДАНИЯ (сначала адрес, потом что проверить):"], []
    last_store = None
    for a in rows:
        if a["store_id"] != last_store:
            lines.append(f"\n🏪 {a['city'] or ''} {a['address'] or a['store_id']}\n   {geo.maps_url(a['address'] or '', 0, 0) if a['address'] else ''}")
            last_store = a["store_id"]
        if a["ticket_type"] == "deal":
            c = db.get_conn(); p = c.execute("SELECT name FROM products WHERE plu=?", (a["source_id"],)).fetchone(); c.close()
            lines.append(f"   • скидка: {p['name'] if p else a['source_id']}")
        elif a["ticket_type"] == "error":
            c = db.get_conn(); e = c.execute("SELECT name,text FROM user_errors WHERE id=?", (a["source_id"],)).fetchone(); c.close()
            lines.append(f"   • обращение: {e['name'] if e else ''} — {e['text'] if e else ''}")
        else:
            lines.append("   • задание: свободный текст (см. сообщение от владельца/админа)")
        btns.append((f"▶ Открыть #{a['id']}", f"tester:open:{a['id']}"))
    btns.append(("🔙 Назад", "tester:start"))
    await cb.message.edit_text("\n".join(lines), reply_markup=kb._kb(btns)); await cb.answer()

@router.callback_query(F.data.startswith("tester:open:"))
async def topen(cb: CallbackQuery, state: FSMContext):
    aid = int(cb.data.split(":")[2])
    c = db.get_conn()
    a = c.execute("SELECT * FROM tester_assignments WHERE id=? AND assigned_to=?", (aid, cb.from_user.id)).fetchone()
    c.close()
    if not a: await cb.answer("Задание не найдено", show_alert=True); return
    if a["ticket_type"] == "task":
        await cb.message.answer("📝 Это текстовое задание — выполни и отметь в отчёте."); await cb.answer(); return
    # deal / error → карточка товара и старт сверки ТСД (общий FSM из testing.py)
    if a["ticket_type"] == "deal":
        c = db.get_conn()
        d = c.execute("""SELECT d.*, pr.name, pr.img_url FROM deals d JOIN products pr ON pr.plu=d.plu
            WHERE d.store_id=? AND d.plu=?""", (a["store_id"], a["source_id"])).fetchone()
        c.close()
        if not d: await cb.answer("Скидка уже неактивна", show_alert=True); return
        row = dict(d)
    else:
        c = db.get_conn()
        e = c.execute("SELECT * FROM user_errors WHERE id=?", (a["source_id"],)).fetchone()
        p = db.last_price(e["store_id"], e["plu"]) if e["store_id"] and e["plu"] else None
        c.close()
        if not p: await cb.answer("Нет данных товара", show_alert=True); return
        row = dict(p); row["name"] = e["name"] or p["name"]; row["img_url"] = row.get("img_url") or ""
    sid = row["store_id"]
    c = db.get_conn()
    cur = c.execute("INSERT INTO tester_sessions (tester_id,store_id,started_at) VALUES(?,?,?)", (cb.from_user.id, sid, db.now_ts()))
    ses = cur.lastrowid; c.commit(); c.close()
    TST._SESS[cb.from_user.id] = ses
    TST._CURR[cb.from_user.id] = row
    txt = cards.tester_card(row["name"], row["stock"], row["regular"], row["price"], "неизвестно", row["promo_type"] or "нет", row["plu"])
    mk = kb.tester_card_kb(row["plu"])
    if row.get("img_url"): await cb.message.answer_photo(row["img_url"], caption=txt, reply_markup=mk)
    else: await cb.message.answer(txt, reply_markup=mk)
    await state.set_state(TST.G.tsd)
    await cb.message.answer("Введите цену с ТСД в формате 100.99", reply_markup=kb.tsd_kb())
    await cb.answer()

@router.callback_query(F.data == "tester:stats")
async def tstats(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    rs = c.execute("SELECT * FROM tester_sessions WHERE tester_id=? ORDER BY id DESC LIMIT 10", (cb.from_user.id,)).fetchall()
    tot = c.execute("SELECT COALESCE(SUM(total_items),0) i, COALESCE(SUM(errors_found),0) e, COUNT(*) c FROM tester_sessions WHERE tester_id=?", (cb.from_user.id,)).fetchone()
    c.close()
    acc = (1 - tot["e"] / tot["i"]) * 100 if tot["i"] else 100
    lines = [f"📊 МОЯ СТАТИСТИКА\nточек: {tot['c']} | товаров: {tot['i']} | ошибок: {tot['e']} | точность ТСД: {acc:.1f}%\n\nПоследние сессии:"]
    for r in rs:
        ratio = (r["errors_found"] / r["total_items"] * 100) if r["total_items"] else 0
        when = datetime.fromtimestamp(r["started_at"], cfg.MSK).strftime("%d.%m %H:%M")
        lines.append(f"• {when} | {r['store_id']} | {r['errors_found']}/{r['total_items']} ({ratio:.0f}%) {'💥' if ratio >= 20 else '🟢'}")
    await cb.message.edit_text("\n".join(lines), reply_markup=kb.back("main:back")); await cb.answer()
