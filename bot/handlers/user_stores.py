# bot/handlers/user_stores.py v4.0 — замок нажатий, 3 сек, ✅ у добавленных, «Назад» везде, свободное добавление
import re
import time
import asyncio
import hashlib
from datetime import datetime
from urllib.parse import unquote
from aiogram import Router, F
from aiogram.types import (Message, CallbackQuery, ReplyKeyboardMarkup,
                           KeyboardButton, ReplyKeyboardRemove)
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
NET_TIMEOUT = 3
_BUSY = set()
_CACHE = {"ts": 0.0, "rows": []}

GEO_KB = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="📍 Отправить мою геопозицию", request_location=True)],
              [KeyboardButton(text="❌ Отменить")]],
    resize_keyboard=True, one_time_keyboard=True)

NOISE = re.compile(r"пятёрочк|пятерочк|супермаркет|яндекс|рейтинг|отзыв|узнать|подробнее|"
                   r"телефон|часы|работ|маршрут|карт|http|фото|посмотреть|построить", re.I)
STOP_WORDS = {"москва", "россия", "город", "улица", "дом", "корпус", "корп", "строение",
              "стр", "проспект", "шоссе", "переулок", "бульвар", "набережная", "площадь",
              "магазин", "супермаркет", "пятёрочка", "пятерочка", "яндекс", "карты",
              "район", "округ", "область", "поселок", "посёлок", "деревня", "село"}


class US(StatesGroup):
    geo = State()
    query = State()


def guard(fn):
    """Замок: одно действие пользователя за раз. Повторное нажатие не встаёт в очередь."""
    async def wrapper(*args, **kwargs):
        ev = None
        for v in list(args) + list(kwargs.values()):
            if isinstance(v, (CallbackQuery, Message)):
                ev = v
                break
        uid = ev.from_user.id if ev else 0
        if uid in _BUSY:
            if isinstance(ev, CallbackQuery):
                try:
                    await ev.answer("⏳ Подожди, обрабатываю предыдущее нажатие")
                except Exception:
                    pass
            return
        _BUSY.add(uid)
        try:
            return await fn(*args, **kwargs)
        finally:
            _BUSY.discard(uid)
    wrapper.__name__ = fn.__name__
    wrapper.__wrapped__ = fn
    return wrapper


# ---------- данные ----------
def _heal(uid):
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
    return db.get_user_stores(uid)


def _paid_ids(uid):
    """Заглушки OSM/L ещё не магазины — слоты тарифа не занимают."""
    return [x for x in _ids(uid) if not x.startswith(("OSM", "L"))]


def _limit(uid):
    u = db.get_user(uid)
    if u and u["tariff_id"]:
        c = db.get_conn()
        t = c.execute("SELECT max_stores FROM tariffs WHERE id=?", (u["tariff_id"],)).fetchone()
        c.close()
        if t and t["max_stores"]:
            return int(t["max_stores"])
    return 10


def _city(uid):
    u = db.get_user(uid)
    return (u["city"] if u else "") or "Москва"


def _del_lock(uid):
    """24 часа — только на УДАЛЕНИЕ. Добавление свободное."""
    if db.stores_change_allowed(uid):
        return ""
    u = db.get_user(uid)
    return datetime.fromtimestamp((u["last_stores_change"] or 0) + 86400, cfg.MSK).strftime("%d.%m %H:%M")


def _all():
    now = time.monotonic()
    if _CACHE["rows"] and now - _CACHE["ts"] < 30:
        return _CACHE["rows"]
    c = db.get_conn()
    rs = c.execute("SELECT store_id,address,city,lon,lat,status FROM stores WHERE status IN ('active','expected')").fetchall()
    c.close()
    _CACHE["rows"] = [dict(r) for r in rs]
    _CACHE["ts"] = now
    return _CACHE["rows"]


def _drop_cache():
    _CACHE["ts"] = 0.0


def _dist(km):
    return str(int(km * 1000)) + " м" if km < 1 else f"{km:.1f} км"


def _near(lon, lat, limit=10):
    rows = [dict(r) for r in _all()]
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


def _pick(rows, uid, page=0, pages=1):
    mine = set(_ids(uid))
    b = []
    for r in rows:
        sid = r["store_id"]
        mark = "✅ " if sid in mine else "➕ "
        label = mark + r["address"][:36]
        if "km" in r:
            label += " · " + _dist(r["km"])
        b.append((label, ("user:sthas:" if sid in mine else "user:stadd:") + sid))
    if pages > 1:
        b += [("⬅️", "user:stpg:" + str(max(0, page - 1))), ("➡️", "user:stpg:" + str(min(pages - 1, page + 1)))]
    b += [("📍 Рядом со мной", "user:stgeo"), ("🔗 По ссылке или адресу", "user:stlink"),
          ("🔙 К моим магазинам", "user:stores")]
    return kb._kb(b)


def _tools():
    return kb._kb([("➕ Добавить из списка", "user:st:add"), ("📍 Рядом со мной", "user:stgeo"),
                   ("🔗 По ссылке или адресу", "user:stlink"), ("🔙 К моим магазинам", "user:stores")])


def _notfound_kb():
    return kb._kb([("🌐 Искать в интернете (3 сек)", "user:stnet"),
                   ("🔗 Прислать другой адрес", "user:stlink"),
                   ("📍 Рядом со мной", "user:stgeo"),
                   ("➕ Выбрать из списка", "user:st:add"),
                   ("🔙 К моим магазинам", "user:stores")])


# ---------- разбор адреса ----------
def _url_of(raw):
    um = re.search(r"https?://[^\s]+", raw)
    return um.group(0).rstrip(".,;)}]") if um else ""


def _clean_text(raw):
    url = _url_of(raw)
    txt = raw.replace(url, " ") if url else raw
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    keep = [l for l in lines if not NOISE.search(l)]
    if not keep:
        keep = lines[:1]
    return " ".join(keep[:2]).strip()


def _coords_in_text(raw):
    t = unquote(raw)
    for pat in (r"ll=(-?\d+\.\d+)[,\s]+(-?\d+\.\d+)",
                r"whatshere\[point\]=(-?\d+\.\d+)[,\s]+(-?\d+\.\d+)",
                r"point=(-?\d+\.\d+)[,\s]+(-?\d+\.\d+)"):
        mm = re.search(pat, t)
        if mm:
            return float(mm.group(1)), float(mm.group(2))
    return None


def _match_local(raw):
    out, seen = [], set()

    def add(r):
        if r["store_id"] not in seen:
            seen.add(r["store_id"])
            out.append(r)

    mm = re.search(r"\b([A-Z0-9]{4})\b", raw)
    if mm:
        s = db.get_store(mm.group(1))
        if s:
            add(dict(s))
    coords = _coords_in_text(raw)
    if coords:
        near = _near(coords[0], coords[1], 8)
        if near and near[0]["km"] <= 1.0:
            for r in near:
                add(r)
    clean = _clean_text(raw).lower().replace("ё", "е")
    words = [w for w in re.findall(r"[а-я]{4,}", clean) if w not in STOP_WORDS]
    nums = re.findall(r"\d+", clean)
    house = nums[0] if nums else ""
    if words:
        street = words[0]
        for r in _all():
            a = (r["address"] or "").lower().replace("ё", "е")
            if street not in a:
                continue
            if house and not re.search(r"\b" + house + r"\b", a):
                continue
            add(dict(r))
    if not out and len(words) > 1:
        for r in _all():
            a = (r["address"] or "").lower().replace("ё", "е")
            if all(w in a for w in words[:2]):
                add(dict(r))
    return out


async def _coords_online(raw, city):
    url = _url_of(raw)
    addr = _clean_text(raw)
    if url:
        try:
            html = await asyncio.wait_for(asyncio.to_thread(geo.fetch_html, url), NET_TIMEOUT)
            c = geo.parse_coords(html) if html else None
            if c:
                return c, addr
        except Exception:
            pass
    if addr:
        try:
            c = await asyncio.wait_for(asyncio.to_thread(geo.geocode, city + ", " + addr), NET_TIMEOUT)
            if c:
                return c, addr
        except Exception:
            pass
    return None, addr


# ---------- меню ----------
@router.callback_query(F.data == "user:stores")
@guard
async def my_stores(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    uid = cb.from_user.id
    _heal(uid)
    ids = _ids(uid)
    rows = db.store_addresses(ids)
    _paid = _paid_ids(uid)
    _dead = len(ids) - len(_paid)
    txt = "🏪 ТВОИ МАГАЗИНЫ (" + str(len(_paid)) + "/" + str(_limit(uid)) + ")\n"
    if _dead:
        txt += "⏳ Ещё " + str(_dead) + " точ. ждёт подтверждения кода — слоты не занимают.\n"
    txt += "\n".join("• " + r["address"] for r in rows) if rows else "Пока нет ни одного — добавь хотя бы один."
    txt += "\n\n➕ Добавлять можно свободно (до лимита тарифа).\n➖ Убирать — 1 раз в 24 часа."
    b = [("➕ Добавить из списка", "user:st:add"), ("📍 Рядом со мной", "user:stgeo"),
         ("🔗 По ссылке или адресу", "user:stlink")]
    if rows:
        b.append(("➖ Убрать магазин", "user:st:del"))
        b.append(("✅ Готово", "user:stdone"))
    b.append(("🔙 Назад", "main:back"))
    await cb.message.edit_text(txt, reply_markup=kb._kb(b))


@router.callback_query(F.data == "user:st:add")
@guard
async def st_add(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    uid = cb.from_user.id
    if len(_paid_ids(uid)) >= _limit(uid):
        await cb.message.edit_text("Достигнут лимит тарифа: " + str(_limit(uid)) + " магазинов.\nУбери один, чтобы добавить новый.",
                                   reply_markup=_tools())
        return
    city = _city(uid)
    rows, pages = _page(city, 0)
    if not rows:
        await cb.message.edit_text("В городе " + city + " пока нет магазинов в базе.\nИспользуй 📍 геолокацию или 🔗 ссылку.",
                                   reply_markup=_tools())
        return
    await cb.message.edit_text("🏪 " + city + " — стр. 1 из " + str(pages) + "\n✅ — уже у тебя, ➕ — добавить",
                               reply_markup=_pick(rows, uid, 0, pages))


@router.callback_query(F.data.startswith("user:stpg:"))
@guard
async def st_pg(cb: CallbackQuery):
    await cb.answer()
    page = int(cb.data.split(":")[2])
    uid = cb.from_user.id
    city = _city(uid)
    rows, pages = _page(city, page)
    await cb.message.edit_text("🏪 " + city + " — стр. " + str(page + 1) + " из " + str(pages),
                               reply_markup=_pick(rows, uid, page, pages))


@router.callback_query(F.data.startswith("user:sthas:"))
@guard
async def st_has(cb: CallbackQuery):
    await cb.answer("Этот магазин уже в твоём списке ✅", show_alert=True)


# ---------- 📍 гео ----------
@router.callback_query(F.data == "user:stgeo")
@guard
async def st_geo(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(US.geo)
    await cb.message.answer("📍 Нажми кнопку внизу «📍 Отправить мою геопозицию» — покажу список ближайших магазинов.",
                            reply_markup=GEO_KB)


@router.message(StateFilter(US.geo), F.text == "❌ Отменить")
@guard
async def geo_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Отменено.", reply_markup=ReplyKeyboardRemove())
    await m.answer("🏪 Раздел магазинов:", reply_markup=_tools())


@router.message(StateFilter(US.geo), F.location)
@guard
async def geo_in_state(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("✅ Геопозиция получена", reply_markup=ReplyKeyboardRemove())
    await _show_near(m, m.location.longitude, m.location.latitude)


@router.message(StateFilter(US.geo))
@guard
async def geo_hint(m: Message):
    await m.answer("Нажми «📍 Отправить мою геопозицию» внизу экрана или «❌ Отменить».", reply_markup=GEO_KB)


@router.message(F.location)
@guard
async def geo_any(m: Message, state: FSMContext):
    if await state.get_state():
        return
    await _show_near(m, m.location.longitude, m.location.latitude)


async def _show_near(m: Message, lon, lat):
    # геопозиция из чата становится центром карты в мини-аппе: внутри Telegram гео недоступно
    db.sset(f"ugeo:{m.from_user.id}", f"{lon},{lat}")
    rows = _near(lon, lat, 10)
    if not rows:
        await m.answer("В базе пока нет магазинов. Пришли 🔗 ссылку или адрес.", reply_markup=_tools())
        return
    txt = "📍 БЛИЖАЙШИЕ МАГАЗИНЫ:\n" + "\n".join(
        f"{i}. {r['address']} — {_dist(r['km'])}" for i, r in enumerate(rows, 1))
    await m.answer(txt, reply_markup=_pick(rows, m.from_user.id))


# ---------- 🔗 ссылка / адрес ----------
@router.callback_query(F.data == "user:stlink")
@guard
async def st_link(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(US.query)
    await cb.message.answer("🔗 Пришли одно из:\n• ссылку на магазин в Яндекс.Картах\n• адрес (например: Снежная 16)\n• код магазина (например: 5156)",
                            reply_markup=kb.back("user:stores"))


@router.message(StateFilter(US.query), F.text)
@guard
async def query_in(m: Message, state: FSMContext):
    uid = m.from_user.id
    raw = (m.text or "").strip()
    rows = _match_local(raw)
    if rows:
        await state.clear()
        await m.answer("✅ Нашёл в базе (" + str(len(rows)) + "):", reply_markup=_pick(rows[:8], uid))
        return
    await state.set_state(US.query)
    await state.update_data(raw=raw)
    await m.answer("❌ В базе не нашёл: " + (_clean_text(raw) or raw)[:80] +
                   "\n\nПопробуй другой способ: напиши «улица и дом» (Снежная 16), выбери из списка, "
                   "или нажми 🌐 — поищу в интернете (не дольше 3 сек).",
                   reply_markup=_notfound_kb())


@router.callback_query(F.data == "user:stnet")
@guard
async def st_net(cb: CallbackQuery, state: FSMContext):
    await cb.answer("Ищу в интернете…")
    uid = cb.from_user.id
    data = await state.get_data()
    raw = data.get("raw", "")
    if not raw:
        await cb.message.edit_text("Не помню запрос. Пришли адрес ещё раз.", reply_markup=_tools())
        return
    coords, addr = await _coords_online(raw, _city(uid))
    await state.clear()
    if coords:
        near = _near(coords[0], coords[1], 8)
        if near and near[0]["km"] <= 2:
            await cb.message.edit_text("Нашёл рядом с этим адресом:", reply_markup=_pick(near, uid))
            return
        title = addr or "Магазин по ссылке"
        sid = "L" + hashlib.md5(title.encode()).hexdigest()[:6].upper()
        if not db.get_store(sid):
            db.upsert_store(sid, sid, _city(uid), title, coords[0], coords[1])
            db.sset("discover:" + sid, title)
            db.sset("ustore_addr:" + sid, title)
            _drop_cache()
        db.set_user_store(uid, sid)
        await cb.message.edit_text("✅ Добавил как 🟡 ожидающий магазин:\n" + title +
                                   "\nТочный код подтянется на дневной волне.",
                                   reply_markup=kb.back("user:stores"))
        return
    await cb.message.edit_text("❌ И в интернете не нашёл (Яндекс не отдал координаты за 3 сек).\n"
                               "Напиши просто «улица и дом» — например: Седова 13\n"
                               "или выбери магазин из списка.",
                               reply_markup=_notfound_kb())


# ---------- добавление / удаление ----------
@router.callback_query(F.data.startswith("user:stadd:"))
@guard
async def st_added(cb: CallbackQuery, state: FSMContext):
    await cb.answer("Магазин добавлен ✅")
    uid = cb.from_user.id
    sid = cb.data.split(":")[2]
    if sid in _ids(uid):
        return
    if len(_paid_ids(uid)) >= _limit(uid):
        await cb.message.answer("Лимит тарифа: " + str(_limit(uid)) + " магазинов.", reply_markup=kb.back("user:stores"))
        return
    s = db.get_store(sid)
    if not s:
        await cb.message.answer("Магазин не найден", reply_markup=kb.back("user:stores"))
        return
    db.set_user_store(uid, sid)
    if s["status"] == "expected" and not sid.startswith("L"):
        db.set_store_status(sid, "active", "system", uid, "выбран пользователем")
    await my_stores(cb, state)


@router.callback_query(F.data == "user:st:del")
@guard
async def st_del(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    rows = db.store_addresses(_ids(uid))
    if not rows:
        await cb.message.edit_text("Список пуст", reply_markup=_tools())
        return
    nxt = _del_lock(uid)
    if nxt:
        await cb.message.edit_text("⏳ Убирать магазин можно 1 раз в 24 часа.\nСледующее удаление: " + nxt,
                                   reply_markup=kb.back("user:stores"))
        return
    await cb.message.edit_text("Какой магазин убрать? (удаление — 1 раз в 24 ч)", reply_markup=kb._kb(
        [("➖ " + r["address"][:40], "user:stdel:" + r["store_id"]) for r in rows] + [("🔙 Назад", "user:stores")]))


@router.callback_query(F.data.startswith("user:stdel:"))
@guard
async def st_deleted(cb: CallbackQuery, state: FSMContext):
    await cb.answer("Магазин убран")
    uid = cb.from_user.id
    if _del_lock(uid):
        await cb.message.edit_text("⏳ Убирать можно 1 раз в 24 часа.", reply_markup=kb.back("user:stores"))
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
    db.mark_stores_change(uid)
    await my_stores(cb, state)


@router.callback_query(F.data == "user:stdone")
@guard
async def st_done(cb: CallbackQuery, state: FSMContext):
    await cb.answer("✅ Готово")
    await show_main(cb.bot, cb.from_user.id, state)
