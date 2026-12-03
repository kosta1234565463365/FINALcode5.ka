# bot/handlers/user_stores.py v1.1 — исправлен импорт StateFilter
import re
import hashlib
from datetime import datetime
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from core import db
from core import config as cfg
from bot import keyboards as kb
from bot.handlers.start import show_main
from utils import geo

router = Router()
PAGE = 8


class US(StatesGroup):
    geo = State()
    query = State()


def _heal(uid):
    """Если временная точка заменена парсером — перепривязываем подписку."""
    c = db.get_conn()
    orphan = c.execute("""SELECT us.store_id FROM user_stores us
                          LEFT JOIN stores s ON s.store_id=us.store_id
                          WHERE us.user_id=? AND s.store_id IS NULL""", (uid,)).fetchall()
    c.close()
    for r in orphan:
        sid = r["store_id"]
        addr = db.sget("ustore_addr:" + sid, "")
        real = None
        if addr:
            c = db.get_conn()
            q = c.execute("SELECT store_id FROM stores WHERE address=? AND store_id NOT LIKE 'L%' LIMIT 1", (addr,)).fetchone()
            c.close()
            if q:
                real = q["store_id"]
        if real:
            db.set_user_store(uid, real)
        db.del_user_store(uid, sid)


def _ids(uid):
    _heal(uid)
    return db.get_user_stores(uid)


def _limit(uid):
    u = db.get_user(uid)
    if u and u["tariff_id"]:
        c = db.get_conn()
        t = c.execute("SELECT max_stores FROM tariffs WHERE id=?", (u["tariff_id"],)).fetchone()
        c.close()
        if t and t["max_stores"]:
            return int(t["max_stores"])
    return 10


def _free(uid):
    u = db.get_user(uid)
    return not u or not (u["last_stores_change"] or 0) or not db.get_user_stores(uid)


def _city(uid):
    u = db.get_user(uid)
    return (u["city"] if u else "") or "Москва"


def _lock(uid):
    if _free(uid) or db.stores_change_allowed(uid):
        return ""
    u = db.get_user(uid)
    return datetime.fromtimestamp((u["last_stores_change"] or 0) + 86400, cfg.MSK).strftime("%d.%m %H:%M")


def _all():
    c = db.get_conn()
    rs = c.execute("SELECT store_id,address,city,lon,lat,status FROM stores WHERE status IN ('active','expected')").fetchall()
    c.close()
    return [dict(r) for r in rs]


def _dist(km):
    return str(int(km * 1000)) + " м" if km < 1 else f"{km:.1f} км"


def _near(lon, lat, limit=10):
    rows = _all()
    for r in rows:
        r["km"] = geo.haversine(lon, lat, r["lon"], r["lat"])
    rows.sort(key=lambda r: r["km"])
    return rows[:limit]


def _page(city, page):
    c = db.get_conn()
    total = c.execute("SELECT COUNT(*) c FROM stores WHERE city=? AND status IN ('active','expected')", (city,)).fetchone()["c"]
    rs = c.execute("""SELECT store_id,address FROM stores WHERE city=? AND status IN ('active','expected')
                      ORDER BY address LIMIT ? OFFSET ?""", (city, PAGE, page * PAGE)).fetchall()
    c.close()
    return [dict(r) for r in rs], max(1, (total + PAGE - 1) // PAGE)


def _pick(rows, page=0, pages=1):
    b = []
    for r in rows:
        label = "➕ " + r["address"][:38]
        if "km" in r:
            label += " · " + _dist(r["km"])
        b.append((label, "user:stadd:" + r["store_id"]))
    if pages > 1:
        b += [("⬅️", "user:stpg:" + str(max(0, page - 1))), ("➡️", "user:stpg:" + str(min(pages - 1, page + 1)))]
    b += [("📍 Рядом со мной", "user:stgeo"), ("🔗 По ссылке или адресу", "user:stlink"), ("🔙 К моим магазинам", "user:stores")]
    return kb._kb(b)


def _tools():
    return kb._kb([("📍 Рядом со мной", "user:stgeo"), ("🔗 По ссылке или адресу", "user:stlink"), ("🔙 К моим магазинам", "user:stores")])


@router.callback_query(F.data == "user:stores")
async def my_stores(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    uid = cb.from_user.id
    ids = _ids(uid)
    rows = db.store_addresses(ids)
    txt = "🏪 ТВОИ МАГАЗИНЫ (" + str(len(ids)) + "/" + str(_limit(uid)) + ")\n"
    txt += "\n".join("• " + r["address"] for r in rows) if rows else "Пока нет ни одного — добавь хотя бы один."
    txt += "\n\nПервый набор выбираешь свободно. После «Готово» смена — 1 раз в 24 ч." if _free(uid) else "\n\nСмена набора — 1 раз в 24 часа."
    b = [("➕ Добавить из списка", "user:st:add"), ("📍 Рядом со мной", "user:stgeo"), ("🔗 По ссылке или адресу", "user:stlink")]
    if rows:
        b.append(("➖ Убрать магазин", "user:st:del"))
    if rows and _free(uid):
        b.append(("✅ Готово", "user:stdone"))
    b.append(("🔙 Назад", "main:back"))
    await cb.message.edit_text(txt, reply_markup=kb._kb(b))
    await cb.answer()


@router.callback_query(F.data == "user:st:add")
async def st_add(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    uid = cb.from_user.id
    nxt = _lock(uid)
    if nxt:
        await cb.answer("Смена набора 1 раз в 24 ч. Можно с " + nxt, show_alert=True)
        return
    if len(_ids(uid)) >= _limit(uid):
        await cb.answer("Лимит тарифа: " + str(_limit(uid)) + " магазинов.", show_alert=True)
        return
    city = _city(uid)
    rows, pages = _page(city, 0)
    if not rows:
        await cb.message.edit_text("В городе " + city + " пока нет магазинов в базе. Используй 📍 геолокацию или 🔗 ссылку.", reply_markup=_tools())
        await cb.answer()
        return
    await cb.message.edit_text("🏪 " + city + " — стр. 1 из " + str(pages), reply_markup=_pick(rows, 0, pages))
    await cb.answer()


@router.callback_query(F.data.startswith("user:stpg:"))
async def st_pg(cb: CallbackQuery):
    page = int(cb.data.split(":")[2])
    city = _city(cb.from_user.id)
    rows, pages = _page(city, page)
    await cb.message.edit_text("🏪 " + city + " — стр. " + str(page + 1) + " из " + str(pages), reply_markup=_pick(rows, page, pages))
    await cb.answer()


@router.callback_query(F.data == "user:stgeo")
async def st_geo(cb: CallbackQuery, state: FSMContext):
    await state.set_state(US.geo)
    await cb.message.edit_text("📍 Пришли свою геолокацию: скрепка → Геопозиция (можно «Моя геопозиция»).\nПокажу 10 ближайших магазинов с расстоянием.")
    await cb.answer()


async def _show_near(m: Message, lon, lat):
    rows = _near(lon, lat, 10)
    if not rows:
        await m.answer("В базе пока нет магазинов. Пришли 🔗 ссылку на магазин или адрес — добавлю точку.", reply_markup=_tools())
        return
    await m.answer("📍 Ближайшие магазины (нажми, чтобы добавить):", reply_markup=_pick(rows))


@router.message(StateFilter(US.geo), F.location)
async def geo_in_state(m: Message, state: FSMContext):
    await state.clear()
    await _show_near(m, m.location.longitude, m.location.latitude)


@router.message(F.location)
async def geo_any(m: Message, state: FSMContext):
    if await state.get_state():
        return
    await _show_near(m, m.location.longitude, m.location.latitude)


@router.callback_query(F.data == "user:stlink")
async def st_link(cb: CallbackQuery, state: FSMContext):
    await state.set_state(US.query)
    await cb.message.edit_text("🔗 Пришли одно из:\n• ссылку на магазин в Яндекс.Картах\n• адрес (например: Москва, ул. Снежная, 16)\n• код магазина (например: 5156)")
    await cb.answer()


@router.message(StateFilter(US.query), F.text)
async def query_in(m: Message, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    raw = (m.text or "").strip()
    um = re.search(r"https?://[^\s]+", raw)
    url = um.group(0).rstrip(".,;)}]") if um else ""
    addr = raw.replace(url, "").strip() if url else raw
    q = geo.parse_query(raw)

    if q and q[0] == "code":
        s = db.get_store(q[1])
        if s:
            await m.answer("Нашёл магазин по коду:", reply_markup=_pick([dict(s)]))
            return

    if addr:
        cand = [r for r in _all() if addr.lower() in r["address"].lower()]
        if cand:
            await m.answer("Нашёл в базе:", reply_markup=_pick(cand[:8]))
            return

    coords = None
    if q and q[0] == "coords":
        coords = q[1]
    if not coords and url:
        try:
            coords = geo.parse_coords(geo.fetch_html(url))
        except Exception:
            coords = None
    if not coords and addr:
        try:
            coords = geo.geocode(_city(uid) + ", " + addr)
        except Exception:
            coords = None

    if coords:
        rows = _near(coords[0], coords[1], 8)
        if rows and rows[0]["km"] <= 2:
            await m.answer("Ближайшие к этому адресу:", reply_markup=_pick(rows))
            return
        title = addr or "Магазин по ссылке"
        sid = "L" + hashlib.md5(title.encode()).hexdigest()[:6].upper()
        if not db.get_store(sid):
            db.upsert_store(sid, sid, _city(uid), title, coords[0], coords[1])
            db.sset("discover:" + sid, title)
            db.sset("ustore_addr:" + sid, title)
        db.set_user_store(uid, sid)
        await m.answer("✅ Магазин добавлен как 🟡 ожидающий:\n" + title +
                       "\nТочный код магазина подтянется на ближайшей дневной волне.", reply_markup=kb.back("user:stores"))
        return

    await m.answer("Не смог определить адрес. Пришли ссылку из Яндекс.Карт или адрес с улицей и домом.", reply_markup=_tools())


@router.callback_query(F.data.startswith("user:stadd:"))
async def st_added(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    sid = cb.data.split(":")[2]
    if _lock(uid):
        await cb.answer("Смена набора 1 раз в 24 ч.", show_alert=True)
        return
    if sid in _ids(uid):
        await cb.answer("Этот магазин уже у тебя ✅", show_alert=True)
        return
    if len(_ids(uid)) >= _limit(uid):
        await cb.answer("Лимит тарифа: " + str(_limit(uid)) + " магазинов.", show_alert=True)
        return
    s = db.get_store(sid)
    if not s:
        await cb.answer("Магазин не найден", show_alert=True)
        return
    db.set_user_store(uid, sid)
    if s["status"] == "expected" and not sid.startswith("L"):
        db.set_store_status(sid, "active", "system", uid, "выбран пользователем")
    if not _free(uid):
        db.mark_stores_change(uid)
    await cb.answer("Магазин добавлен ✅", show_alert=True)
    await my_stores(cb, state)


@router.callback_query(F.data == "user:st:del")
async def st_del(cb: CallbackQuery):
    rows = db.store_addresses(_ids(cb.from_user.id))
    if not rows:
        await cb.answer("Список пуст", show_alert=True)
        return
    await cb.message.edit_text("Какой магазин убрать?", reply_markup=kb._kb(
        [("➖ " + r["address"][:40], "user:stdel:" + r["store_id"]) for r in rows] + [("🔙 Назад", "user:stores")]))
    await cb.answer()


@router.callback_query(F.data.startswith("user:stdel:"))
async def st_deleted(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    if _lock(uid):
        await cb.answer("Смена набора 1 раз в 24 ч.", show_alert=True)
        return
    sid = cb.data.split(":")[2]
    db.del_user_store(uid, sid)
    c = db.get_conn()
    n = c.execute("SELECT COUNT(*) c FROM user_stores WHERE store_id=?", (sid,)).fetchone()["c"]
    c.close()
    if not n:
        s = db.get_store(sid)
        if s and s["status"] == "active":
            db.set_store_status(sid, "expected", "system", uid, "нет подписчиков на магазин")
    if not _free(uid):
        db.mark_stores_change(uid)
    await cb.answer("Магазин убран ❌", show_alert=True)
    await my_stores(cb, state)


@router.callback_query(F.data == "user:stdone")
async def st_done(cb: CallbackQuery, state: FSMContext):
    db.mark_stores_change(cb.from_user.id)
    await cb.answer("✅ Набор сохранён", show_alert=True)
    await show_main(cb.bot, cb.from_user.id, state)
