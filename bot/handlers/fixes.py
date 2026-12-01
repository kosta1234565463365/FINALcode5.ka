# bot/handlers/fixes.py v2.0 — патч-раутер; добавление по ссылке МГНОВЕННО (без браузера/IPC), активация днём
import re, hashlib
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, BufferedInputFile, Message
from aiogram.fsm.context import FSMContext

from core import db, audit, tasks
from core import config as cfg
from bot import keyboards as kb, cards, fsm
from bot.handlers.start import role_of, show_main
from bot.handlers import testing as TST
from bot.handlers import filters as fl
from bot.handlers import stats as ST
from bot.handlers import programming as PR
from utils import geo

router = Router()
router_tail = Router()
CAT_NAMES = [c.split(" ", 1)[1] for c in kb.CATS]
OFF = "!"
_T = {}
DEFAULTS = {"announce_city": "📢 Объявление для вашего города скоро появится."}

def _cats_raw(u):
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    return [] if raw == [OFF] else raw

def _clean_addr(raw, url):
    txt = raw.replace(url, "") if url else raw
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    keep = [l for l in lines if not re.search(r"пятёрочк|пятерочк|супермаркет|яндекс|рейтинг|узнать|отзыв|http", l, re.I)]
    return ", ".join(keep[:2])

async def _safe(cb, fn):
    try:
        await fn(cb)
    except Exception as e:
        try: await cb.message.answer(f"⚠️ Ошибка раздела: {type(e).__name__}: {e}")
        except Exception: pass
        try: await cb.answer()
        except Exception: pass

@router.callback_query(F.data == "stats:main")
async def stats_main(cb): await _safe(cb, ST.smain)
@router.callback_query(F.data == "filt:main")
async def filt_main(cb): await _safe(cb, fl.fmain)
@router.callback_query(F.data == "prog:main")
async def prog_main(cb): await _safe(cb, PR.pmain)

@router.callback_query(F.data == "user:cats")
async def cats(cb):
    u = db.get_user(cb.from_user.id); on = _cats_raw(u)
    marked = [c for c in kb.CATS if c.split(" ", 1)[1] in on]
    await cb.message.edit_text("📂 Каталоги Искателя (тап — вкл/выкл):", reply_markup=kb.cats_kb(marked))
    await cb.answer()

@router.callback_query(F.data.startswith("user:cat:"))
async def cat_toggle(cb):
    u = db.get_user(cb.from_user.id); raw = _cats_raw(u)
    name = CAT_NAMES[int(cb.data.split(":")[2])]
    if name in raw: raw.remove(name)
    else: raw.append(name)
    db.set_user_field(cb.from_user.id, "cats_on", ",".join(raw or [OFF]))
    await cb.answer(); await cats(cb)

@router.callback_query(F.data == "user:cats:off")
async def cats_off(cb):
    db.set_user_field(cb.from_user.id, "cats_on", OFF)
    await cb.answer("Все каталоги выключены"); await cats(cb)

@router.callback_query(F.data == "stores:net")
async def stores_net(cb):
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🟣 Пятёрочка:", reply_markup=kb.stores_net_kb())
    await cb.answer()

@router.callback_query(F.data == "tester:list")
async def tester_list(cb):
    if cb.from_user.id in TST._SESS: await TST.glist(cb)
    else: await cb.answer("Сессия не найдена, начните заново", show_alert=True)

@router.callback_query(F.data == "test:card")
async def test_card(cb):
    eid = TST._CURR.get(("err", cb.from_user.id))
    if not eid: await cb.answer("Нет обращения", show_alert=True); return
    c = db.get_conn(); e = c.execute("SELECT * FROM user_errors WHERE id=?", (eid,)).fetchone(); c.close()
    p = db.last_price(e["store_id"], e["plu"]) if e["store_id"] and e["plu"] else None
    if not p: await cb.answer("Нет данных товара", show_alert=True); return
    await cb.message.answer(cards.tester_card(e["name"] or p["name"], p["stock"], p["regular"], p["price"], "неизвестно", p["promo_type"] or "нет", e["plu"]),
                            reply_markup=kb.tester_card_kb(e["plu"]))
    await cb.answer()

@router.callback_query(F.data.startswith("acc:ref:"))
async def acc_ref(cb):
    rid = int(cb.data.split(":")[2])
    c = db.get_conn(); r = c.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
    p = c.execute("SELECT * FROM payments WHERE id=?", (r["payment_id"],)).fetchone() if r else None
    c.close()
    if not r: await cb.answer("Возврат не найден", show_alert=True); return
    txt = (f"↩️ ВОЗВРАТ #{rid} | {'полный' if r['refund_type'] == 'full' else 'дубль'}\nПлатёж #{p['id']} | {p['amount_rub']} ₽ | {r['status']}")
    btns = []
    if r["status"] == "await_owner" and role_of(cb.from_user.id) == "owner":
        btns += [("✅ Одобрить", f"acc:appr:{rid}"), ("❌ Отклонить", f"acc:rej:{rid}")]
    if r["status"] == "approved": btns += [("✅ Возврат выполнен", f"acc:exec:{rid}")]
    btns.append(("🔙 Назад", "acc:refunds"))
    await cb.message.answer(txt, reply_markup=kb._kb(btns)); await cb.answer()

@router.callback_query(F.data.startswith("user:nc:"))
async def nc_card(cb):
    nid = int(cb.data.split(":")[2])
    c = db.get_conn(); n = c.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone(); c.close()
    if not n: await cb.answer("Уведомление не найдено", show_alert=True); return
    kind = n["kind"] or "real"
    if kind == "hidden": text = cards.deal_hidden(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])
    elif kind == "restock": text = cards.restock(n["name"], n["price"], n["pct"], 0, n["stock"], n["addr"])
    else: text = cards.deal_real(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])
    mk = kb.card_kb(n["plu"], hidden=(kind == "hidden"), staff=(role_of(cb.from_user.id) in ("owner", "admin")))
    if n["img_url"]:
        from utils import media
        raw = await media.fetch_image(n["img_url"])
        if raw:
            await cb.message.answer_photo(BufferedInputFile(raw, filename="p.jpg"), caption=text, reply_markup=mk)
            await cb.answer(); return
    await cb.message.answer(text, reply_markup=mk); await cb.answer()

@router.callback_query(F.data.in_({"owner:switch", "admin:switch"}))
async def oswitch(cb):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text("🔄 Сменить роль:", reply_markup=kb._kb([("🎧 Оператор", "owner:as:operator"), ("🧪 Тестировщик", "owner:as:tester")]))
    await cb.answer()

@router.callback_query(F.data.startswith("owner:as:"))
async def oas(cb):
    role = cb.data.split(":")[2]
    db.sset(f"actas:{cb.from_user.id}", role)
    await cb.message.edit_text(f"Вы в роли: {role}. Возврат — внизу.", reply_markup=kb.main_menu(role, on_shift=True, back=True))
    await cb.answer()

@router.callback_query(F.data == "owner:back")
async def oback(cb):
    db.sset(f"actas:{cb.from_user.id}", "")
    await show_main(cb.bot, cb.from_user.id); await cb.answer()

@router.callback_query(F.data == "txt:list")
async def xlist(cb):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    if not c.execute("SELECT COUNT(*) c FROM bot_texts").fetchone()["c"]:
        c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES('announce_city',?,1)", (DEFAULTS["announce_city"],)); c.commit()
    rs = c.execute("SELECT * FROM bot_texts ORDER BY id").fetchall(); c.close()
    await cb.message.edit_text("✏️ ШАБЛОНЫ:", reply_markup=kb._kb([(f"{r['template_key']}: {r['text'][:32]}", f"txt:edit:{r['id']}") for r in rs] + [("➕ Добавить", "txt:new"), ("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data.startswith("txt:edit:"))
async def xedit(cb):
    tid = int(cb.data.split(":")[2]); _T[cb.from_user.id] = tid
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (tid,)).fetchone(); c.close()
    await cb.message.edit_text(f"📝 {r['template_key']}\n\n{r['text']}", reply_markup=kb._kb([("✏️ Редактировать", f"txt:go:{tid}"), ("🔄 Сброс", f"txt:reset:{tid}"), ("🔙 Назад", "txt:list")]))
    await cb.answer()

@router.callback_query(F.data.startswith("txt:go:"))
async def xgo(cb, state: FSMContext):
    await state.set_state(fsm.TextEdit.value); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("Введите новый текст:"); await cb.answer()

@router.message(StateFilter(fsm.TextEdit.value))
async def xval(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    c = db.get_conn(); old = c.execute("SELECT * FROM bot_texts WHERE id=?", (data["tid"],)).fetchone()
    c.execute("UPDATE bot_texts SET text=?, is_default=0, edited_by=?, edited_at=? WHERE id=?", ((m.text or "")[:1000], m.from_user.id, db.now_ts(), data["tid"]))
    c.commit(); c.close()
    audit.log(m.from_user.id, "text_edited", "bot_texts", data["tid"], before={"text": old["text"]}, after={"text": m.text})
    await m.answer("✅ Шаблон обновлён.", reply_markup=kb.back("txt:list"))

@router.callback_query(F.data.startswith("txt:reset:"))
async def xreset(cb):
    tid = int(cb.data.split(":")[2])
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (tid,)).fetchone()
    d = DEFAULTS.get(r["template_key"])
    if d: c.execute("UPDATE bot_texts SET text=?, is_default=1 WHERE id=?", (d, tid))
    else: c.execute("UPDATE bot_texts SET is_default=1 WHERE id=?", (tid,))
    c.commit(); c.close()
    await cb.answer("🔄 Сброшено", show_alert=True); await xlist(cb)

@router.callback_query(F.data == "txt:new")
async def xnew(cb, state: FSMContext):
    c = db.get_conn(); cur = c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES(?,?,0)", (f"custom_{db.now_ts()}", "Новый шаблон"))
    tid = cur.lastrowid; c.commit(); c.close()
    await state.set_state(fsm.TextEdit.value); await state.update_data(tid=tid)
    await cb.message.answer("Введите текст нового шаблона:"); await cb.answer()

@router.callback_query(F.data == "access:grant")
async def grant_start(cb, state: FSMContext):
    await state.set_state(fsm.Access.username)
    await cb.message.edit_text("🎫 Введите юзернейм сотрудника (без @):"); await cb.answer()

@router.message(StateFilter(fsm.Access.username))
async def grant_uname(m: Message, state: FSMContext):
    un = (m.text or "").strip().lstrip("@")
    c = db.get_conn(); u = c.execute("SELECT * FROM users WHERE username=?", (un,)).fetchone(); c.close()
    if not u:
        await m.answer("Пользователь не найден. Пусть сначала нажмёт /start. Введите юзернейм ещё раз:")
        return
    await state.set_state(fsm.Access.fullname); await state.update_data(uid=u["user_id"])
    await m.answer("Введите имя и фамилию:")

@router.message(StateFilter(fsm.Access.fullname))
async def grant_fname(m: Message, state: FSMContext):
    data = await state.get_data()
    await state.update_data(fullname=(m.text or "").strip())
    await state.set_state(fsm.Access.code)
    await m.answer(f"Выдать {data.get('fullname', (m.text or '').strip())} роль:", reply_markup=kb.grant_kb(role_of(m.from_user.id) == "owner"))

@router.callback_query(F.data.startswith("access:role:"))
async def grant_role(cb, state: FSMContext):
    data = await state.get_data(); await state.clear()
    r = cb.data.split(":")[2]; my = role_of(cb.from_user.id)
    if r in ("admin", "accountant", "sim") and my != "owner":
        await cb.answer("Эту роль выдаёт только Владелец", show_alert=True); return
    uid = data.get("uid")
    if not uid: await cb.answer("Сессия потеряна, начните заново", show_alert=True); return
    c = db.get_conn(); u = c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone(); c.close()
    db.set_staff_role(uid, r, data.get("fullname", ""), u["username"], cb.from_user.id)
    audit.log(cb.from_user.id, f"role_grant_{r}", "staff", uid)
    await cb.bot.send_message(uid, f"✅ Вам выдана роль: {r}. Нажмите /start.")
    await cb.answer("✅ Роль выдана", show_alert=True)

@router.message(StateFilter(fsm.StoreForm.link))
async def store_link(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    ctx = data.get("ctx", "search")
    raw = (m.text or "").strip()
    um = re.search(r"https?://[^\s<>\"']+", raw)
    url = um.group(0).rstrip(".,;)}]") if um else ""
    q = geo.parse_query(raw)
    s = None
    if q and q[0] == "code": s = db.get_store(q[1])
    elif q and q[0] == "address": s = db.search_store(q[1])
    elif q and q[0] == "coords":
        lon, lat = q[1]
        c = db.get_conn(); rows = c.execute("SELECT * FROM stores").fetchall(); c.close()
        best = min((dict(r) for r in rows), key=lambda r: geo.haversine(lon, lat, r["lon"], r["lat"]), default=None)
        if best and geo.haversine(lon, lat, best["lon"], best["lat"]) <= 0.5: s = best
    if s is None:
        addr = _clean_addr(raw, url)
        coords = geo.geocode("Москва, " + addr) if addr else None
        if coords is None and url:
            coords = geo.parse_coords(geo.fetch_html(url))
        real = geo.geo_http(coords[0], coords[1], db.sget("spuid", "")) if coords else []
        if real:
            sd = real[0]
            sid = str(sd.get("sap_code") or sd.get("id") or sd.get("store_id") or "")
            a = str(sd.get("shop_address") or sd.get("address") or addr)
            slon = float(sd.get("lon") or sd.get("longitude") or coords[0])
            slat = float(sd.get("lat") or sd.get("latitude") or coords[1])
            cty = str(sd.get("store_city") or sd.get("city") or "Москва")
            if sid:
                db.upsert_store(sid, sid, cty, a, slon, slat)
                db.set_store_status(sid, "expected", "system", m.from_user.id, "добавлен по ссылке")
                s = db.get_store(sid)
        if s is None and addr:
            # гарантированное мгновенное добавление (placeholder), активация днём
            sid = "L" + hashlib.md5(addr.encode()).hexdigest()[:6].upper()
            if not db.get_store(sid):
                db.upsert_store(sid, sid, "Москва", addr, coords[0] if coords else 0, coords[1] if coords else 0)
                db.set_store_status(sid, "expected", "system", m.from_user.id, "добавлен по ссылке (ожидает активации)")
            db.sset(f"discover:{sid}", addr)
            s = db.get_store(sid)
            await m.answer(f"✅ Магазин добавлен:\n{s['address']}\nСтатус: ожидает проверки. Каталог подтянется на ближайшей дневной волне.")
            return
    if s is None:
        await m.answer("Магазин не найден, пожалуйста попробуйте отправить еще раз.", reply_markup=kb.back("stores:net"))
        return
    uid = m.from_user.id; role = role_of(uid)
    if ctx == "search":
        await m.answer(cards.store_card(s, geo.maps_url(s["address"], s["lon"], s["lat"])), reply_markup=kb.store_card_kb(s["status"], role == "owner"))
        return
    if ctx == "add":
        if s["status"] == "deleted": db.set_store_status(s["store_id"], "expected", role, uid, "повторное добавление")
        if not s["store_id"].startswith("L"):
            tasks.enqueue("add_store", {"store_id": s["store_id"]}, priority=tasks.P_ADD)
        audit.log(uid, "store_add_queued", "store", s["store_id"])
        await m.answer(f"Найден магазин:\n{s['address']}\n✅ Проверка ответа и ценников запущена.")
        return
    if ctx in ("pause", "del"):
        if role == "owner":
            await m.answer(("⏸ Пауза?" if ctx == "pause" else "🗑 Удалить?") + f"\n{s['address']}",
                           reply_markup=kb.confirm_kb(f"stores:cfmO:{s['store_id']}:{ctx}", "stores:no"))
        else:
            await state.set_state(fsm.StoreForm.code); await state.update_data(sid=s["store_id"], action=ctx)
            await m.answer("Введите пароль (5 ошибок = бан 24ч):")
        return
    await m.answer(cards.store_card(s), reply_markup=kb.back("stores:net"))

@router_tail.callback_query()
async def unknown(cb):
    await cb.answer("Кнопка пока не подключена", show_alert=True)
