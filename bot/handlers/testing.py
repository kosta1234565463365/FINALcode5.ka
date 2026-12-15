# bot/handlers/testing.py v1.0 CANON — раздел «Тестирование» у владельца/админа + FSM сверки ТСД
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
_SESS, _ITEMS, _CURR, _BC = {}, {}, {}, {}

class G(StatesGroup):
    link = State(); tsd = State(); paper = State(); stock = State(); photo = State(); num = State()

def _pct(uid): return int(db.sget(f"testpct:{uid}", "50"))

@router.callback_query(F.data == "test:main")
async def gmain(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin", "tester"): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🧪 ТЕСТИРОВАНИЕ\nВыберите действие:", reply_markup=kb.testing_kb(_pct(cb.from_user.id)))
    await cb.answer()

@router.callback_query(F.data == "test:pct")
async def gpct(cb: CallbackQuery):
    await cb.message.edit_text(f"Порог скидки (сейчас {_pct(cb.from_user.id)}): будут показаны товары со скидкой от {_pct(cb.from_user.id)} до 100%",
                               reply_markup=kb.test_pct_kb()); await cb.answer()

@router.callback_query(F.data.startswith("test:p:"))
async def gpctset(cb: CallbackQuery, state: FSMContext):
    v = cb.data.split(":")[2]
    if v == "m":
        await state.set_state(G.num); await cb.message.edit_text("Введите % вручную:"); await cb.answer(); return
    db.sset(f"testpct:{cb.from_user.id}", v); await cb.answer(f"Порог {v}%"); await gmain(cb)

@router.message(StateFilter(G.num))
async def gnum(m: Message, state: FSMContext):
    await state.clear()
    try: n = max(1, min(100, int(m.text.strip())))
    except ValueError: await m.answer("Нужно число"); return
    db.sset(f"testpct:{m.from_user.id}", str(n)); await m.answer(f"Порог {n}%", reply_markup=kb.back("test:main"))

@router.callback_query(F.data == "test:start")
async def gstart(cb: CallbackQuery):
    await cb.message.edit_text("Выберите сеть:", reply_markup=kb._kb([("🟣 Пятёрочка", "test:net:5ka"), ("🔴 Магнит", "test:net:x"), ("🟡 Дикси", "test:net:x"), ("🔙 Назад", "test:main")]))
    await cb.answer()

@router.callback_query(F.data.startswith("test:net:"))
async def gnet(cb: CallbackQuery, state: FSMContext):
    if cb.data.split(":")[2] != "5ka":
        await cb.message.edit_text("Раздел еще в разработке.", reply_markup=kb.back("test:main")); await cb.answer(); return
    await state.set_state(G.link)
    await cb.message.edit_text("Пришлите ссылку из Яндекс карт на адрес магазина:"); await cb.answer()

@router.message(StateFilter(G.link))
async def glink(m: Message, state: FSMContext):
    await state.clear()
    s = fl.find_store(m.text or "")
    if not s: await m.answer("Магазин не найден, пожалуйста попробуйте отправить еще раз."); return
    c = db.get_conn()
    cur = c.execute("INSERT INTO tester_sessions (tester_id,store_id,started_at) VALUES(?,?,?)", (m.from_user.id, s["store_id"], db.now_ts()))
    sid = cur.lastrowid; c.commit(); c.close()
    _SESS[m.from_user.id] = sid
    await m.answer(f"Найден магазин\nадрес: {s['address']}", reply_markup=kb._kb([("📦 Скидки для проверки", "test:list"), ("🔙 Назад", "test:main")]))

@router.callback_query(F.data == "test:list")
async def glist(cb: CallbackQuery):
    sid = _SESS.get(cb.from_user.id)
    c = db.get_conn()
    ses = c.execute("SELECT * FROM tester_sessions WHERE id=?", (sid,)).fetchone() if sid else None
    rows = c.execute("""SELECT d.*, pr.name, pr.img_url FROM deals d JOIN products pr ON pr.plu=d.plu
        WHERE d.store_id=? AND d.status='active' ORDER BY d.price""", (ses["store_id"],)).fetchall() if ses else []
    c.close()
    rows = [dict(r) for r in rows if ses and (1 - r["price"] / r["regular"]) * 100 >= _pct(cb.from_user.id)] if ses else []
    _ITEMS[cb.from_user.id] = rows
    if not rows: await cb.message.answer("Нет скидок для проверки.", reply_markup=kb.back("test:main")); await cb.answer(); return
    txt = "\n".join(f"{i}. {r['name']}" + (" ✅" if any else "") for i, r in enumerate(rows, 1))
    await cb.message.answer("Товары для проверки:\n" + txt, reply_markup=kb.nums_kb(list(range(1, len(rows) + 1)), prefix="test:item"))
    await cb.answer()

@router.callback_query(F.data.startswith("test:item:"))
async def gitem(cb: CallbackQuery, state: FSMContext):
    n = int(cb.data.split(":")[2]); rows = _ITEMS.get(cb.from_user.id) or []
    if not (1 <= n <= len(rows)): await cb.answer(); return
    r = rows[n - 1]; _CURR[cb.from_user.id] = r
    txt = cards.tester_card(r["name"], r["stock"], r["regular"], r["price"], "неизвестно", r["promo_type"] or "нет", r["plu"])
    mk = kb.tester_card_kb(r["plu"])
    if r["img_url"]: await cb.message.answer_photo(r["img_url"], caption=txt, reply_markup=mk)
    else: await cb.message.answer(txt, reply_markup=mk)
    await state.set_state(G.tsd)
    await cb.message.answer("Введите цену с ТСД в формате 100.99", reply_markup=kb.tsd_kb())
    await cb.answer()

@router.callback_query(F.data.startswith("tester:bc:"))
async def gbc(cb: CallbackQuery):
    plu = cb.data.split(":")[2]; key = (cb.from_user.id, plu)
    if _BC.get(key):
        try: await cb.bot.delete_message(cb.from_user.id, _BC[key])
        except Exception: pass
        _BC.pop(key, None); await cb.answer("Свёрнуто"); return
    from utils.barcode import code128_png
    from aiogram.types import BufferedInputFile
    buf = code128_png(plu)
    m = await cb.bot.send_photo(cb.from_user.id, BufferedInputFile(buf.getvalue(), filename="bc.png"), caption=f"🟨 PLU {plu}")
    _BC[key] = m.message_id; await cb.answer()

@router.callback_query(F.data == "tester:tsd:none")
async def gtsdnone(cb: CallbackQuery, state: FSMContext):
    await state.update_data(tsd=None); await _paper(cb, state)

@router.message(StateFilter(G.tsd))
async def gtsd(m: Message, state: FSMContext):
    try: v = float((m.text or "").replace(",", "."))
    except ValueError: await m.answer("Формат 100.99"); return
    await state.update_data(tsd=v); await _paper(m, state, True)

async def _paper(cb, state, is_msg=False):
    await state.set_state(G.paper)
    tgt = cb.answer if not is_msg else None
    if is_msg: await cb.answer("Введите цену с бумажного ценника в формате 100.99", reply_markup=kb.paper_kb())
    else: await cb.message.edit_text("Введите цену с бумажного ценника в формате 100.99", reply_markup=kb.paper_kb()); await cb.answer()

@router.callback_query(F.data == "tester:paper:none")
async def gpapnone(cb: CallbackQuery, state: FSMContext):
    await state.update_data(paper=None); await _promo(cb)

@router.message(StateFilter(G.paper))
async def gpap(m: Message, state: FSMContext):
    try: v = float((m.text or "").replace(",", "."))
    except ValueError: await m.answer("Формат 100.99"); return
    await state.update_data(paper=v); await _promo(m, True)

async def _promo(cb, is_msg=False):
    if is_msg: await cb.answer("Какая акция на товар?", reply_markup=kb.promo_kb())
    else: await cb.message.edit_text("Какая акция на товар?", reply_markup=kb.promo_kb()); await cb.answer()

@router.callback_query(F.data.startswith("tester:promo:"))
async def gpromo(cb: CallbackQuery, state: FSMContext):
    names = {0: "Нет акций", 1: "Нужна карта Х5", 2: "1+1", 3: "2+1", 4: "% от 2шт", 5: "% от 3шт", 6: "% от 4шт"}
    await state.update_data(promo=names[int(cb.data.split(":")[2])])
    await state.set_state(G.stock)
    await cb.message.edit_text("Введите остаток. Если нет товара вообще то введите 0, если его много >25, то введите 25+")
    await cb.answer()

@router.message(StateFilter(G.stock))
async def gstock(m: Message, state: FSMContext):
    try: v = float((m.text or "").strip().replace("+", ""))
    except ValueError: await m.answer("Число (0 или 25+)"); return
    await state.update_data(stock=v); await state.set_state(G.photo)
    await m.answer("📸 Пришлите фото (бумажный ценник + экран ТСД) — обязательно:")

@router.message(StateFilter(G.photo), F.photo)
async def gphoto(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    r = _CURR.get(m.from_user.id); sid = _SESS.get(m.from_user.id)
    if not r or not sid: await m.answer("Сессия потеряна, начните заново."); return
    tsd, paper, stock, promo = data.get("tsd"), data.get("paper"), data.get("stock"), data.get("promo")
    mism = 0
    if tsd is not None and abs(tsd - r["price"]) > 0.01: mism += 1
    if paper is not None and abs(paper - r["price"]) > 0.01: mism += 1
    if stock is not None and abs(stock - min(r["stock"], 25)) > 0.5: mism += 1
    if promo and promo != (r["promo_type"] or "Нет акций"): mism += 1
    c = db.get_conn()
    c.execute("""INSERT INTO tester_reports (session_id,plu,api_price,tsd_price,paper_price,api_stock,real_stock,promo_type,photo_msg_id,ts)
        VALUES(?,?,?,?,?,?,?,?,?,?)""", (sid, r["plu"], r["price"], tsd, paper, r["stock"], stock, promo, m.message_id, db.now_ts()))
    c.execute("UPDATE tester_sessions SET total_items=total_items+1, errors_found=errors_found+? WHERE id=?", (1 if mism else 0, sid))
    ses = c.execute("SELECT * FROM tester_sessions WHERE id=?", (sid,)).fetchone(); c.close()
    # истина = ТСД
    if tsd is not None and abs(tsd - r["price"]) > 0.01:
        if tsd > r["price"]:
            db.record_price(r["store_id"], r["plu"], r["name"], r["regular"], tsd, r["stock"], source="tsd")
            if tsd >= r["regular"] * 0.999: db.set_deal_status(r["store_id"], r["plu"], "ended")
        else:
            db.record_price(r["store_id"], r["plu"], r["name"], r["regular"], tsd, r["stock"], source="tsd")
            for u in db.get_conn().execute("SELECT user_id FROM active_alerts WHERE plu=? GROUP BY user_id", (r["plu"],)).fetchall():
                db.push_notification(u["user_id"], r["store_id"], "", r["plu"], r["name"], r["price"], tsd,
                                     round((1 - tsd / r["price"]) * 100), r["stock"], 0, r["img_url"] or "",
                                     f"📦 ЦЕНА СТАЛА ЕЩЕ НИЖЕ! {r['price']:.0f}₽ → {tsd:.0f}₽", "lower")
            db.get_conn().close()
    if stock is not None and stock < r["stock"]:
        db.record_price(r["store_id"], r["plu"], r["name"], r["regular"], tsd or r["price"], stock, source="tsd")
        if stock <= 1: db.set_deal_status(r["store_id"], r["plu"], "paused_stock")
    if mism and ses["errors_found"] == 1:
        db.add_alert(f"🧪 Первая ошибка ТСД в сессии {sid}: {r['name']} (бот {r['price']:.0f} / ТСД {tsd})", "info", r["store_id"])
    if mism:
        db.create_user_error(m.from_user.id, r["store_id"], r["plu"], r["name"],
                             f"{mism}|бот: {r['price']:.0f}₽ ост {r['stock']:.0f} | тестер: ТСД {tsd} бумага {paper} ост {stock} акция {promo}", "tester")
    rep = (f"📋 ОТЧЁТ ЗАПИСАН\nсовпадений: {0 if mism else 'все'}\nнесовпадений: {mism}\nТСД: {tsd}\nбумага: {paper}\nакция: {promo}\nостаток: {stock}")
    await m.answer(rep, reply_markup=kb._kb([("🔁 Перезаписать отчёт", "test:rewrite"), ("🏁 Завершить проверку", "test:finish"), ("🔙 К списку", "test:list")]))

@router.callback_query(F.data == "test:rewrite")
async def grewrite(cb: CallbackQuery, state: FSMContext):
    await state.set_state(G.tsd)
    await cb.message.edit_text("Введите цену с ТСД в формате 100.99", reply_markup=kb.tsd_kb()); await cb.answer()

@router.callback_query(F.data == "test:finish")
async def gfinish(cb: CallbackQuery):
    sid = _SESS.get(cb.from_user.id)
    c = db.get_conn(); ses = c.execute("SELECT * FROM tester_sessions WHERE id=?", (sid,)).fetchone()
    c.execute("UPDATE tester_sessions SET finalized=1, finished_at=? WHERE id=?", (db.now_ts(), sid)); c.commit(); c.close()
    if not ses or not ses["total_items"]:
        await cb.answer("Нет проверенных товаров", show_alert=True); return
    ratio = ses["errors_found"] / ses["total_items"]
    s = db.get_store(ses["store_id"])
    if ratio >= cfg.TSD_BREAK_RATIO:
        db.set_store_status(ses["store_id"], "broken", "tester", cb.from_user.id, f"ТСД {ratio:.0%} расхождений")
        db.add_alert(f"💥 {ses['store_id']}: итог ТСД {ratio:.0%} → Сломанный", "warn", ses["store_id"])
        res = f"💥 Магазин переведён в Сломанный ({ratio:.0%})."
    else:
        res = f"🟢 Магазин остаётся Активным ({ratio:.0%} < 20%)."
        if s["status"] == "broken":
            db.set_store_status(ses["store_id"], "active" if db.get_conn().execute("SELECT COUNT(*) c FROM user_stores WHERE store_id=?", (ses["store_id"],)).fetchone()["c"] else "expected",
                                "system", None, f"Автовозврат: доля снизилась до {ratio:.1%} ({ses['errors_found']} из {ses['total_items']})")
            db.get_conn().close()
    c = db.get_conn()
    asg = c.execute("SELECT * FROM tester_assignments WHERE assigned_to=? AND status='open'", (cb.from_user.id,)).fetchall()
    for a in asg:
        if a["ticket_type"] == "error": db.archive_error(a["source_id"])
        c.execute("UPDATE tester_assignments SET status='done', finished_at=? WHERE id=?", (db.now_ts(), a["id"]))
    c.commit(); c.close()
    for a in asg:
        if a["ticket_type"] == "error":
            db.add_alert(f"✅ Обращение #{a['source_id']} решено тестировщиком, ушло в архив", "info")
    audit.log(cb.from_user.id, "session_finalized", "session", sid, after={"ratio": ratio})
    await cb.message.answer(f"🏁 Проверка завершена: {ses['errors_found']} из {ses['total_items']} = {ratio:.1%}\n{res}", reply_markup=kb.back("test:main"))

def _err_rows(source):
    return db.list_errors(source, "open")

@router.callback_query(F.data == "test:errors:t")
async def gerrt(cb: CallbackQuery):
    rows = _err_rows("tester")
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🔴 Ошибки от тестирования:\n" +
        "\n".join(cards.error_line(i, "", "", r["store_id"], r["plu"], "🔴" if (r["text"] or "0|").split("|")[0].isdigit() and int((r["text"] or "0").split("|")[0]) >= 3 else "🟡", r["name"])
                  for i, r in enumerate(rows, 1)) or "пусто",
        reply_markup=kb._kb([(f"#{r['id']}", f"test:ecard:{r['id']}") for r in rows] + [("🔙 Назад", "test:main")]))
    await cb.answer()

@router.callback_query(F.data == "test:errors:u")
async def gerru(cb: CallbackQuery):
    rows = _err_rows("user")
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "👤 Ошибки от пользователей:\n" +
        "\n".join(f"{i}. #{r['id']} {r['store_id']} {r['name']}" for i, r in enumerate(rows, 1)) or "пусто",
        reply_markup=kb._kb([(f"#{r['id']}", f"test:ecard:{r['id']}") for r in rows] + [("🔙 Назад", "test:main")]))
    await cb.answer()

@router.callback_query(F.data.startswith("test:ecard:"))
async def gecard(cb: CallbackQuery):
    eid = int(cb.data.split(":")[2])
    c = db.get_conn(); e = c.execute("SELECT * FROM user_errors WHERE id=?", (eid,)).fetchone(); c.close()
    if not e: await cb.answer("Нет обращения", show_alert=True); return
    _CURR[("err", cb.from_user.id)] = eid
    p = db.last_price(e["store_id"], e["plu"]) if e["store_id"] and e["plu"] else None
    head = f"🗂 Обращение #{eid}\n{e['store_id']} | {e['plu']}\n{e['name']}\n"
    body = e["text"] if e["source"] == "user" else ("Сводка бот/тестер:\n" + (e["text"] or "").split("|", 1)[-1])
    mk = kb.error_card_kb(bool(e["assigned_to"]))
    if p and p["img_url"]: await cb.message.answer_photo(p["img_url"], caption=head + body, reply_markup=mk)
    else: await cb.message.answer(head + body, reply_markup=mk)
    await cb.answer()

@router.callback_query(F.data == "test:assign")
async def gasg(cb: CallbackQuery):
    eid = _CURR.get(("err", cb.from_user.id))
    c = db.get_conn(); ts = c.execute("SELECT * FROM staff WHERE role='tester' AND is_active=1").fetchall(); c.close()
    await cb.message.answer("Кому назначить?", reply_markup=kb.pick_staff_kb(ts, f"test:asg:{eid}")); await cb.answer()

@router.callback_query(F.data.startswith("test:asg:"))
async def gasgto(cb: CallbackQuery):
    p = cb.data.split(":"); eid, tid = int(p[2]), int(p[3])
    db.assign_error(eid, tid)
    c = db.get_conn(); e = c.execute("SELECT * FROM user_errors WHERE id=?", (eid,)).fetchone()
    c.execute("INSERT INTO tester_assignments (ticket_type,source_id,store_id,assigned_to,assigned_by,status,sla_deadline,created_at) VALUES('error',?,?,?,?,'open',?,?)",
              (eid, e["store_id"], tid, cb.from_user.id, db.now_ts() + cfg.SLA_H * 3600, db.now_ts())); c.commit(); c.close()
    st = db.get_staff(tid)
    await cb.answer(f"назначено: {st['full_name']}", show_alert=True)

@router.callback_query(F.data == "test:done")
async def gdone(cb: CallbackQuery):
    eid = _CURR.get(("err", cb.from_user.id))
    db.archive_error(eid); audit.log(cb.from_user.id, "error_archived", "error", eid)
    await cb.answer("✅ Обработано: ушло в архив", show_alert=True)

@router.callback_query(F.data == "test:archive")
async def garch(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM user_errors WHERE status='archived' ORDER BY id DESC LIMIT 30").fetchall(); c.close()
    from datetime import datetime
    await cb.message.edit_text("🗂 Архив обращений:\n" + "\n".join(
        f"№{r['id']} — решено 🟢 от {datetime.fromtimestamp(r['resolved_at'] or r['created_at'], cfg.MSK).strftime('%d.%m %H:%M')}" for r in rs) or "пусто",
        reply_markup=kb._kb([(f"#{r['id']}", f"test:ecard:{r['id']}") for r in rs] + [("🔙 Назад", "test:main")]))
    await cb.answer()
