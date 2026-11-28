# bot/handlers/mass_discount.py v1.0 CANON — массовые скидки: только владельцу/админу
from aiogram import Router, F
from aiogram.types import CallbackQuery
from core import db, audit
from core.config import MASS_SHARE
from bot import keyboards as kb, cards
from bot.handlers.start import role_of
from bot.handlers import channel as CH

router = Router()
_ROWS = {}

def _ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

def _mass_rows():
    c = db.get_conn()
    out = []
    for cr in c.execute("SELECT DISTINCT city FROM stores WHERE status='active'"):
        city = cr["city"]
        total = c.execute("SELECT COUNT(*) c FROM stores WHERE city=? AND status='active'", (city,)).fetchone()["c"]
        if not total: continue
        rs = c.execute("""SELECT d.plu, d.price, d.regular, pr.name, COUNT(DISTINCT d.store_id) cnt
            FROM deals d JOIN stores s ON s.store_id=d.store_id JOIN products pr ON pr.plu=d.plu
            WHERE s.city=? AND s.status='active' AND d.status='active'
            GROUP BY d.plu, d.price HAVING cnt > ? ORDER BY cnt DESC""", (city, total * MASS_SHARE)).fetchall()
        for r in rs:
            stores = c.execute("""SELECT s.address FROM deals d JOIN stores s ON s.store_id=d.store_id
                WHERE d.plu=? AND d.price=? AND s.status='active'""", (r["plu"], r["price"])).fetchall()
            out.append({"city": city, "plu": r["plu"], "price": r["price"], "regular": r["regular"],
                        "name": r["name"], "cnt": r["cnt"], "share": r["cnt"] / total * 100,
                        "stores": [s["address"] for s in stores]})
    c.close(); return out

@router.callback_query(F.data == "mass:list")
async def mlist(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    rows = _mass_rows(); _ROWS[cb.from_user.id] = rows
    if not rows:
        await cb.message.edit_text("🌊 Массовых скидок сейчас нет (порог: >2% магазинов города).", reply_markup=kb.back("main:back"))
        await cb.answer(); return
    txt = "🌊 МАССОВЫЕ СКИДКИ (только для владельца/админа):\n" + "\n".join(
        f"{i}. {r['city']} · {r['name']} · {r['price']:.0f}₽ · {r['cnt']} магазинов ({r['share']:.1f}% сети)"
        for i, r in enumerate(rows, 1))
    await cb.message.edit_text(txt, reply_markup=kb._kb([(f"#{i}", f"mass:card:{i}") for i in range(1, len(rows) + 1)] + [("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data.startswith("mass:card:"))
async def mcard(cb: CallbackQuery):
    i = int(cb.data.split(":")[2]); rows = _ROWS.get(cb.from_user.id) or []
    if not (1 <= i <= len(rows)): await cb.answer(); return
    r = rows[i - 1]; _ROWS[("c", cb.from_user.id)] = r
    pct = round((1 - r["price"] / r["regular"]) * 100) if r["regular"] else 0
    txt = (f"🌊 {r['city']} · {r['name']}\nЦена: {r['price']:.0f}₽ (-{pct}%) | магазинов: {r['cnt']} ({r['share']:.1f}% сети)\n" +
           "\n".join(f"• {a}" for a in r["stores"]))
    await cb.message.answer(txt, reply_markup=kb._kb([("👷 На тест", f"mass:test:{i}"), ("✍️ Упаковать пост", f"mass:post:{i}"),
                                                      ("✅ Обработано", f"mass:done:{i}"), ("🔙 Назад", "mass:list")]))
    await cb.answer()

@router.callback_query(F.data.startswith("mass:test:"))
async def mtest(cb: CallbackQuery):
    r = _ROWS.get(("c", cb.from_user.id))
    c = db.get_conn(); ts = c.execute("SELECT * FROM staff WHERE role='tester' AND is_active=1").fetchall(); c.close()
    await cb.message.answer("Кому назначить проверку?", reply_markup=kb.pick_staff_kb(ts, f"mass:testto:{r['plu']}"))
    await cb.answer()

@router.callback_query(F.data.startswith("mass:testto:"))
async def mtestto(cb: CallbackQuery):
    p = cb.data.split(":"); plu, tid = p[2], int(p[3])
    r = _ROWS.get(("c", cb.from_user.id))
    c = db.get_conn()
    c.execute("INSERT INTO tester_assignments (ticket_type,source_id,store_id,assigned_to,assigned_by,status,sla_deadline,created_at) VALUES('deal',?,?,?,?,'open',?,?)",
              (plu, r["stores"][0] and "" or "", tid, cb.from_user.id, db.now_ts() + 86400, db.now_ts()))
    c.commit(); c.close()
    await cb.bot.send_message(tid, f"У вас новое задание!\nтовар: {r['name']} (массовая скидка {r['city']})")
    audit.log(cb.from_user.id, "mass_test_assigned", "plu", plu)
    await cb.answer("✅ Назначено", show_alert=True)

@router.callback_query(F.data.startswith("mass:post:"))
async def mpost(cb: CallbackQuery):
    r = _ROWS.get(("c", cb.from_user.id))
    pct = round((1 - r["price"] / r["regular"]) * 100) if r["regular"] else 0
    text = f"🔥 {r['name']} — {r['price']:.0f}₽ (-{pct}%) сразу в {r['cnt']} магазинах {r['city']}!"
    c = db.get_conn()
    cur = c.execute("INSERT INTO posts (text,style,author_id,status,scheduled_at,created_at) VALUES(?,?,?,'window',?,?)",
                    (text, r["plu"], cb.from_user.id, db.now_ts() + 600, db.now_ts()))
    pid = cur.lastrowid; c.commit(); c.close()
    CH._CUR[cb.from_user.id] = pid
    audit.log(cb.from_user.id, "post_packed", "post", pid)
    await cb.message.answer(f"✍️ Пост #{pid} собран (авто-плашка при окончании акции включена). Окно правки 10 минут:",
                            reply_markup=kb.post_window_kb())
    await cb.answer()

@router.callback_query(F.data.startswith("mass:done:"))
async def mdone(cb: CallbackQuery):
    r = _ROWS.get(("c", cb.from_user.id))
    c = db.get_conn()
    c.execute("UPDATE owner_alerts SET acknowledged=1, ack_by=?, ack_at=? WHERE repeat_group=?",
              (cb.from_user.id, db.now_ts(), f"mass:{r['city']}:{r['plu']}"))
    c.commit(); c.close()
    audit.log(cb.from_user.id, "mass_processed", "plu", r["plu"])
    await cb.answer("✅ Отмечено обработанным", show_alert=True)
