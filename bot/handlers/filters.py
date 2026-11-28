# bot/handlers/filters.py v1.0 CANON — 4 уровня контекста, баннер, авто-сужение
import json
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of
from utils import geo

router = Router()
KEYS = ("store", "city", "district", "net")

def _raw(uid):
    try: return json.loads(db.sget(f"filt:{uid}", "{}") or "{}")
    except Exception: return {}

def get_filters(uid): return _raw(uid)

def set_filter(uid, key, val):
    f = _raw(uid); f[key] = val
    db.sset(f"filt:{uid}", json.dumps(f, ensure_ascii=False))
    if key in ("city", "district"):
        c = db.get_conn()
        rows = c.execute("SELECT store_id, lon, lat FROM stores WHERE district='' OR district IS NULL").fetchall()
        for r in rows:
            c.execute("UPDATE stores SET district=? WHERE store_id=?", (geo.district(r["lat"], r["lon"]), r["store_id"]))
        c.commit(); c.close()

def reset(uid): db.sset(f"filt:{uid}", "{}")

def banner(uid):
    f = _raw(uid)
    if not f: return ""
    names = {"store": "🏪 магазин", "city": "🏙 город", "district": "🧭 округ", "net": "🛒 сеть"}
    return "🚦 СТОИТ ФИЛЬТР: " + ", ".join(f"{names[k]}: {v}" for k, v in f.items() if v) + "\n━━━━━━━━━━\n"

def narrow(uid, rows):
    f = _raw(uid); out = []
    for r in rows:
        d = dict(r)
        if f.get("store") and d.get("store_id") != f["store"]: continue
        if f.get("city") and d.get("city") != f["city"]: continue
        if f.get("district") and (d.get("district") or "") != f["district"]: continue
        if f.get("net") and f["net"] != "all" and d.get("network") != f["net"]: continue
        out.append(d)
    return out

def find_store(text):
    q = geo.parse_query(text or "")
    if not q: return None
    if q[0] == "code": return db.get_store(q[1])
    if q[0] == "address": return db.search_store(q[1])
    if q[0] == "coords":
        lon, lat = q[1]
        c = db.get_conn(); rows = c.execute("SELECT * FROM stores").fetchall(); c.close()
        best = min((dict(r) for r in rows), key=lambda r: geo.haversine(lon, lat, r["lon"], r["lat"]), default=None)
        if best and geo.haversine(lon, lat, best["lon"], best["lat"]) <= 0.5: return best
    return None

@router.callback_query(F.data == "filt:main")
async def fmain(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text(banner(cb.from_user.id) + "🎛 ФИЛЬТРЫ КОНТЕКСТА (4 уровня)\nВсе разделы сужаются до сброса.",
                               reply_markup=kb.filters_kb()); await cb.answer()

@router.callback_query(F.data == "filt:reset")
async def freset(cb: CallbackQuery):
    reset(cb.from_user.id); await cb.answer("❌ Фильтры сброшены", show_alert=True); await fmain(cb)

@router.callback_query(F.data.startswith("filt:set:"))
async def fset(cb: CallbackQuery, state: FSMContext):
    lvl = cb.data.split(":")[2]
    if lvl == "district":
        await cb.message.edit_text("🧭 Округ:", reply_markup=kb._kb([(k, f"filt:dis:{k}") for k in geo.MOSCOW_DISTRICTS] + [("🔙 Назад", "filt:main")], 2))
        await cb.answer(); return
    if lvl == "net":
        await cb.message.edit_text("🛒 Сеть:", reply_markup=kb._kb([("🟣 Пятёрочка", "filt:net:pyaterochka"), ("🔴 Магнит", "filt:net:magnit"), ("🟡 Дикси", "filt:net:dixy"), ("Все сети", "filt:net:all"), ("🔙 Назад", "filt:main")]))
        await cb.answer(); return
    await state.set_state(fsm.Filters.value); await state.update_data(ctx=lvl)
    await cb.message.edit_text("🏪 Ссылка или код магазина:" if lvl == "store" else "🏙 Введите город:"); await cb.answer()

@router.callback_query(F.data.startswith("filt:dis:"))
async def fdis(cb: CallbackQuery):
    set_filter(cb.from_user.id, "district", cb.data.split(":")[2]); await cb.answer("Фильтр установлен"); await fmain(cb)

@router.callback_query(F.data.startswith("filt:net:"))
async def fnet(cb: CallbackQuery):
    set_filter(cb.from_user.id, "net", cb.data.split(":")[2]); await cb.answer("Фильтр установлен"); await fmain(cb)

@router.message(StateFilter(fsm.Filters.value))
async def fval(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    ctx = data["ctx"]
    if ctx == "store":
        s = find_store(m.text)
        if not s: await m.answer("Магазин не найден, попробуйте ещё раз."); return
        set_filter(m.from_user.id, "store", s["store_id"])
    else:
        set_filter(m.from_user.id, ctx, (m.text or "").strip())
    await m.answer("🚦 Фильтр установлен: все разделы сужены.", reply_markup=kb.back("filt:main"))
