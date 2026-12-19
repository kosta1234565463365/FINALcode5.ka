# webapp/api.py v1.0 — API мини-аппа: HMAC-авторизация Telegram, чтение БД, запись настроек
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
DB = os.environ.get("DB_PATH", str(ROOT / "5ka_data.db"))
WEB = Path(__file__).resolve().parent
DAY = 86400
AUTH_TTL = 86400
BOOT_STORES = 900
BOOT_DEALS = 900
HIST_POINTS = 10
RATE_WINDOW = 60
RATE_MAX = 120

CATS = [
    "Снеки и чипсы", "Хлеб и выпечка", "Вода и напитки", "Сладости",
    "Готовая еда", "Замороженные продукты", "Молочные продукты, яйца",
    "Овощи, фрукты, орехи", "Бакалея", "Мясо, птица, колбасы",
    "Рыба и морепродукты", "Здоровый выбор", "Детские товары",
    "Бытовая химия, уборка", "Красота, гигиена, аптека", "Для животных",
    "Кухня, дом, дача", "Сезонные и прочие",
]
CAT_IDX = {n: i for i, n in enumerate(CATS)}
CAT_EMO = ["🥨", "🥖", "🥤", "🍫", "🍱", "🥟", "🥛", "🍏", "🍝", "🥩", "🐟", "🥑", "🧸", "🧼", "💄", "🐾", "🏡", "🌿"]
FALLBACK_CAT = 17

EMO_RULES = [
    ("🥛", ("молок", "молочн")), ("🧀", ("сыр ", "сыр\t", "пармезан", "салями сыр")),
    ("🧈", ("масло слив", "масло крестьян")), ("🥚", ("яйц", "яичн")),
    ("🍦", ("морожен", "пломбир", "эскимо")), ("🥟", ("пельмен", "вареник", "хинкали", "манты", "дамплинг")),
    ("🍞", ("хлеб",)), ("🥖", ("батон ", "багет", "лаваш")), ("🥞", ("блинчик", "блины", "оладь")),
    ("🍫", ("шоколад",)), ("🍬", ("конфет", "карамел", "мармелад", "драже")),
    ("🧁", ("пирожн", "торт", "кекс", "эклер")), ("🍪", ("печенье", "крекер", "вафл", "пряник")),
    ("🥩", ("мясо", "говяд", "свинин", "фарш", "стейк", "вырезк")),
    ("🍗", ("кур", "цыпл", "индей", "ножк", "крылышк", "наггетс")),
    ("🥓", ("колбас", "бекон", "ветчин", "сервелат", "буженин")), ("🌭", ("сосис", "сардел")),
    ("🐟", ("рыба", "сельд", "лосос", "форел", "тунец", "треск", "кильк", "шпрот")),
    ("🦪", ("гребешок", "кревет", "кальмар", "миди", "морепродукт")),
    ("🍅", ("томат", "помидор")), ("🥒", ("огурец", "огурц")), ("🍌", ("банан",)),
    ("🍎", ("яблок",)), ("🍇", ("виноград",)), ("🥔", ("чипс", "картоф")),
    ("🍚", ("рис ", "рис\t", "гречк", "круп")), ("🍝", ("макарон", "спагетти", "лапша")),
    ("☕", ("кофе",)), ("🍵", ("чай ", "чай\t")), ("🫒", ("масло подсолн", "масло оливк", "масло кунжут")),
    ("🧃", ("сок ", "сок\t", "нектар", "морс")), ("💧", ("вода",)), ("🥤", ("напиток", "кола", "лимонад", "квас")),
    ("🍼", ("пюре", "смесь детск", "nestogen", "фрутоняня", "агуша")),
    ("🧼", ("порошок", "стиральн", "средство для", "гель для стирки")),
    ("🧴", ("шампун", "бальзам", "лосьон", "крем")), ("🪥", ("зубная",)),
    ("🐾", ("корм", "для кошек", "для собак", "наполнитель")),
    ("💪", ("протеин", "protein")), ("🥘", ("паэлья", "ризотто", "плов", "рагу")),
    ("🍕", ("пицц", "чебупицц")), ("🌶", ("приправ", "пряност", "специ")),
    ("🧂", ("сахар", "соль", "пудра")), ("🍯", ("мед ", "мед\t", "варень", "джем")),
]

CH_MAP = {"pyaterochka": "x5", "magnit": "mg", "dixy": "dx"}
STORE_TYPES = {
    "MM": "MM", "GM": "GM", "DG": "DG", "ME": "ME", "MC": "MC", "MA": "MA",
    "V1": "V1", "MM_MINI": "MM_MINI", "ZARYAD": "ZARYAD", "DARKSTORE": "DARKSTORE",
    "DG_DARKSTORE": "DARKSTORE", "MO": "MM",
}


def now() -> int:
    return int(time.time())


def load_env() -> None:
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)

app = FastAPI(title="Скидки рядом · API", version="1.0", docs_url=None, redoc_url=None)
_rate: dict[int, list[float]] = {}


# ─────────────────────────── БД ───────────────────────────
def conn(write: bool = False) -> sqlite3.Connection:
    c = sqlite3.connect(DB, timeout=20, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=6000")
    c.execute("PRAGMA synchronous=NORMAL")
    if write:
        c.execute("PRAGMA journal_mode=WAL")
    return c


def sget(c: sqlite3.Connection, k: str, d: str = "") -> str:
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r["v"] if r else d


def sset(c: sqlite3.Connection, k: str, v: Any) -> None:
    c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES(?,?)", (k, str(v)))


def ensure(c: sqlite3.Connection) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
    cols = {r["name"] for r in c.execute("PRAGMA table_info(users)")}
    for col, decl in (("seeker_pct", "INTEGER DEFAULT 50"), ("radar_pct", "INTEGER DEFAULT 5"),
                      ("cats_on", "TEXT DEFAULT ''"), ("last_stores_change", "INTEGER DEFAULT 0")):
        if col not in cols:
            c.execute(f"ALTER TABLE users ADD COLUMN {col} {decl}")
    cols = {r["name"] for r in c.execute("PRAGMA table_info(radar)")}
    for col, decl in (("enabled", "INTEGER DEFAULT 1"), ("plu", "TEXT DEFAULT ''"),
                      ("pct", "INTEGER DEFAULT 5"), ("sort", "INTEGER DEFAULT 0")):
        if col not in cols:
            c.execute(f"ALTER TABLE radar ADD COLUMN {col} {decl}")
    c.commit()


# ─────────────────────── авторизация ───────────────────────
def check_init_data(raw: str) -> dict:
    if not BOT_TOKEN:
        raise HTTPException(503, "BOT_TOKEN не задан на сервере")
    if not raw:
        raise HTTPException(401, "нет initData")
    try:
        pairs = urllib.parse.parse_qsl(raw, keep_blank_values=True, strict_parsing=False)
    except Exception:
        raise HTTPException(401, "битый initData")
    data = dict(pairs)
    got = data.pop("hash", "")
    if not got:
        raise HTTPException(401, "нет подписи")
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, got):
        raise HTTPException(401, "подпись не совпала")
    try:
        age = now() - int(data.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(401, "битый auth_date")
    if age > AUTH_TTL or age < -300:
        raise HTTPException(401, "сессия истекла — открой приложение заново")
    try:
        user = json.loads(data.get("user", "{}"))
    except Exception:
        raise HTTPException(401, "битый user")
    uid = int(user.get("id") or 0)
    if not uid:
        raise HTTPException(401, "нет user.id")
    return {"uid": uid, "user": user}


def limiter(uid: int) -> None:
    t = time.monotonic()
    bucket = [x for x in _rate.get(uid, []) if t - x < RATE_WINDOW]
    if len(bucket) >= RATE_MAX:
        raise HTTPException(429, "слишком часто — подожди минуту")
    bucket.append(t)
    _rate[uid] = bucket


def auth(req: Request) -> dict:
    h = req.headers.get("authorization", "")
    raw = h[4:].strip() if h.lower().startswith("tma ") else req.headers.get("x-init-data", "")
    ctx = check_init_data(raw)
    limiter(ctx["uid"])
    return ctx


def touch_user(c: sqlite3.Connection, ctx: dict) -> sqlite3.Row:
    uid = ctx["uid"]
    u = ctx["user"]
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username", "")
    c.execute("""INSERT INTO users (user_id,username,full_name,role,created_at,last_seen_at)
        VALUES(?,?,?,'user',?,?)
        ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
        full_name=excluded.full_name, last_seen_at=excluded.last_seen_at""",
              (uid, u.get("username", ""), name, now(), now()))
    c.commit()
    return c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()


def role_of(c: sqlite3.Connection, uid: int) -> str:
    if uid == OWNER_ID:
        return "owner"
    r = c.execute("SELECT role FROM staff WHERE user_id=? AND is_active=1", (uid,)).fetchone()
    return r["role"] if r else "user"


def tariff_of(c: sqlite3.Connection, u: sqlite3.Row) -> dict:
    # сервис полностью бесплатный: лимитов по тарифам больше нет
    return {"name": "🆓 Бесплатный", "maxStores": 9999, "maxRadars": 9999}


def _user_point(c: sqlite3.Connection, uid: int, u: sqlite3.Row, geo: Optional[dict]):
    if geo:
        return geo["lat"], geo["lon"]
    city = ((u["city"] if u else "") or "").strip()
    if city:
        r = c.execute("SELECT AVG(lat) la, AVG(lon) lo FROM stores WHERE city=? AND lat IS NOT NULL",
                      (city,)).fetchone()
        if r and r["la"] is not None:
            return r["la"], r["lo"]
    return None


# ─────────────────────── преобразования ───────────────────────
def cat_index(name: str) -> int:
    return CAT_IDX.get((name or "").strip(), FALLBACK_CAT)


def product_emo(name: str, cat: int) -> str:
    s = (name or "").lower().replace("ё", "е")
    for emo, keys in EMO_RULES:
        if any(k in s for k in keys):
            return emo
    return CAT_EMO[cat]


def is_weight(name: str) -> bool:
    s = (name or "").lower()
    return "1кг" in s or "весов" in s or "развес" in s or "охлажденная" in s and "кг" in s


def haversine(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    import math
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def pack_store(r: sqlite3.Row) -> dict:
    keys = r.keys()
    net = (r["network"] if "network" in keys else "pyaterochka") or "pyaterochka"
    st = (r["store_type"] if "store_type" in keys else "") or "MM"
    return {
        "id": r["store_id"], "chain": CH_MAP.get(net, "x5"),
        "address": r["address"] or r["store_id"],
        "lat": float(r["lat"] or 0), "lon": float(r["lon"] or 0),
        "status": r["status"] or "expected",
        "type": STORE_TYPES.get(st.upper(), "MM"),
        "city": r["city"] if "city" in keys else "",
        "district": (r["district"] if "district" in keys else "") or "",
    }


def geo_of(c: sqlite3.Connection, uid: int) -> Optional[dict]:
    raw = sget(c, f"ugeo:{uid}", "")
    if not raw:
        return None
    try:
        lon, lat = raw.split(",")
        return {"lat": float(lat), "lon": float(lon)}
    except Exception:
        return None


def radius_of(c: sqlite3.Connection, uid: int) -> int:
    try:
        v = int(sget(c, f"uradius:{uid}", "3"))
    except ValueError:
        v = 3
    return min(5, max(1, v))


def views_of(c: sqlite3.Connection, uid: int) -> list:
    try:
        v = json.loads(sget(c, f"uviews:{uid}", "[]") or "[]")
        return v if isinstance(v, list) else []
    except Exception:
        return []


def cats_of(u: sqlite3.Row) -> list:
    raw = (u["cats_on"] or "").strip()
    if raw == "!":
        return []
    if not raw:
        return [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    out = []
    for part in raw.split(","):
        i = CAT_IDX.get(part.strip())
        if i is not None and i not in out:
            out.append(i)
    return out or [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]


def build_deals(c: sqlite3.Connection, sids: list[str], limit: int) -> list[dict]:
    if not sids:
        return []
    has_badges = any(r[1] == "badges" for r in c.execute("PRAGMA table_info(products)"))
    badges_col = "pr.badges" if has_badges else "'' AS badges"
    ph = ",".join("?" * len(sids))
    rows = c.execute(f"""
        WITH last AS (SELECT store_id, plu, MAX(ts) mts FROM prices
                      WHERE store_id IN ({ph}) GROUP BY store_id, plu)
        SELECT p.store_id, p.plu, p.regular, p.price, p.discount_pct, p.stock,
               p.promo_type, p.ts, pr.name, pr.category_name, pr.img_url,
               {badges_col},
               COALESCE(p.stock_suspect,0) susp_stock
        FROM prices p
        JOIN last l ON l.store_id=p.store_id AND l.plu=p.plu AND l.mts=p.ts
        LEFT JOIN products pr ON pr.plu=p.plu
        WHERE p.store_id IN ({ph}) AND p.regular > p.price AND p.price > 0
          AND p.stock > 0 AND COALESCE(p.stock_suspect,0)=0
        ORDER BY p.discount_pct DESC, p.price ASC LIMIT ?""",
                     (*sids, *sids, limit)).fetchall()
    if not rows:
        return []

    pairs = {(r["store_id"], r["plu"]) for r in rows}
    hist: dict[tuple, list] = {}
    obs: dict[tuple, set] = {}
    since = now() - 21 * DAY
    c.execute("CREATE TEMP TABLE IF NOT EXISTS _dpairs(store_id TEXT, plu TEXT)")
    c.execute("DELETE FROM _dpairs")
    c.executemany("INSERT INTO _dpairs VALUES(?,?)", list(pairs))
    c.execute("CREATE INDEX IF NOT EXISTS _dpidx ON _dpairs(store_id,plu)")
    hrows = c.execute("""SELECT p.store_id, p.plu, p.price, p.regular, p.ts FROM prices p
        JOIN _dpairs d ON d.store_id=p.store_id AND d.plu=p.plu
        WHERE p.ts>=? ORDER BY p.ts ASC""", (since,)).fetchall()
    for h in hrows:
        k = (h["store_id"], h["plu"])
        if k not in pairs:
            continue
        hist.setdefault(k, []).append({"t": int(h["ts"]) * 1000,
                                       "p": round(float(h["price"]), 2),
                                       "r": round(float(h["regular"] or 0), 2)})
        obs.setdefault(k, set()).add(int(h["ts"]) // DAY)

    base = {}
    for b in c.execute(f"""SELECT store_id, plu, baseline_price FROM baselines
                           WHERE store_id IN ({ph})""", (*sids,)):
        base[(b["store_id"], b["plu"])] = float(b["baseline_price"] or 0)

    out = []
    for i, r in enumerate(rows, 1):
        k = (r["store_id"], r["plu"])
        name = r["name"] or f"Товар {r['plu']}"
        cat = cat_index(r["category_name"])
        reg = round(float(r["regular"] or 0), 2)
        price = round(float(r["price"] or 0), 2)
        pct = int(round(float(r["discount_pct"] or 0)))
        if pct <= 0 and reg > 0:
            pct = int(round((1 - price / reg) * 100))
        b = base.get(k) or reg
        days = len(obs.get(k, set())) or 1
        h = hist.get(k, [{"t": int(r["ts"]) * 1000, "p": price, "r": reg}])
        if len(h) > HIST_POINTS:
            step = len(h) / HIST_POINTS
            h = [h[int(j * step)] for j in range(HIST_POINTS - 1)] + [h[-1]]
        stock = r["stock"]
        try:
            badges = json.loads(r["badges"]) if r["badges"] else []
            if not isinstance(badges, list):
                badges = []
        except Exception:
            badges = []
        out.append({
            "id": f"d{i}", "store": r["store_id"], "plu": str(r["plu"]),
            "name": name, "cat": cat, "emo": product_emo(name, cat),
            "img": r["img_url"] or "",
            "regular": reg, "price": price, "pct": pct,
            "stock": int(stock) if stock is not None else 0,
            "stockSuspect": bool(r["susp_stock"]),
            "baseline": round(b, 2), "days": days,
            "susp": bool(b > 0 and reg > b * 1.03),
            "fresh": days < 7,
            "card": (r["promo_type"] or "") == "card",
            "promo": (r["promo_type"] or "") == "promo",
            "badges": [str(x)[:24] for x in badges[:4]],
            "end": (int(r["ts"]) + 7 * DAY) * 1000,
            "ts": int(r["ts"]) * 1000,
            "hist": h, "unit": "кг" if is_weight(name) else "шт",
        })
    return out


def radar_of(c: sqlite3.Connection, uid: int) -> list[dict]:
    rows = c.execute("""SELECT id, query, enabled, plu, pct, sort FROM radar
                        WHERE user_id=? ORDER BY sort ASC, id ASC""", (uid,)).fetchall()
    out = []
    for r in rows:
        q = r["query"] or ""
        p = c.execute("""SELECT pr.name, pr.category_name FROM products pr
                         WHERE pr.plu=? LIMIT 1""", (r["plu"],)).fetchone() if r["plu"] else None
        if not p:
            p = c.execute("""SELECT name, category_name FROM products
                             WHERE LOWER(name) LIKE ? LIMIT 1""", (f"%{q.lower()}%",)).fetchone()
        cat = cat_index(p["category_name"]) if p else FALLBACK_CAT
        nm = p["name"] if p else q
        out.append({"id": str(r["id"]), "q": nm or q, "plu": r["plu"] or None,
                    "on": bool(r["enabled"]), "pct": int(r["pct"] or 5),
                    "cat": cat, "emo": product_emo(nm, cat)})
    return out


# ─────────────────────────── модели ───────────────────────────
class Prefs(BaseModel):
    radius: Optional[int] = Field(None, ge=1, le=5)
    lat: Optional[float] = None
    lon: Optional[float] = None
    threshold: Optional[int] = Field(None, ge=40, le=99)
    radarPct: Optional[int] = Field(None, ge=1, le=60)
    cats: Optional[list[int]] = None
    muted: Optional[bool] = None


class StoreSel(BaseModel):
    id: str
    on: bool


class StoreBulk(BaseModel):
    ids: list[str] = []
    mode: str = "add"


class RadarIn(BaseModel):
    q: str = ""
    plu: Optional[str] = None
    pct: Optional[int] = Field(None, ge=1, le=60)
    on: Optional[bool] = None
    id: Optional[str] = None
    order: Optional[list[str]] = None


class ViewIn(BaseModel):
    id: Optional[str] = None
    n: str = "Вид"
    f: dict = {}
    min: int = 40


class Report(BaseModel):
    plu: str = ""
    store: str = ""
    text: str


class Ticket(BaseModel):
    text: str


class Refresh(BaseModel):
    plu: str
    store: str = ""


class Sync(BaseModel):
    prefs: Optional[Prefs] = None
    selected: Optional[list[str]] = None
    radar: Optional[list[dict]] = None
    views: Optional[list[dict]] = None


# ─────────────────────────── эндпоинты ───────────────────────────
@app.get("/api/health")
def health(ctx: dict = Depends(auth)):
    return {"ok": True, "ts": now(), "uid": ctx["uid"], "version": "1.0"}


@app.get("/api/bootstrap")
def bootstrap(ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn()
    try:
        ensure(c)
        u = touch_user(c, ctx)
        tar = tariff_of(c, u)
        geo = geo_of(c, uid)
        radius = radius_of(c, uid)
        selected = [r["store_id"] for r in
                    c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))]

        srows = c.execute("""SELECT store_id,address,city,district,lon,lat,status,network,store_type
                             FROM stores WHERE status IN ('active','expected','alarm')""").fetchall()
        stores = [pack_store(r) for r in srows]
        if geo:
            for s in stores:
                s["km"] = round(haversine(geo["lon"], geo["lat"], s["lon"], s["lat"]), 3)
            stores.sort(key=lambda s: s["km"])
        sel_set = set(selected)
        keep = [s for s in stores if s["id"] in sel_set]
        keep += [s for s in stores if s["id"] not in sel_set][:max(0, BOOT_STORES - len(keep))]
        ids = {s["id"] for s in keep}

        scan_ids = sorted(ids | sel_set)
        # свои точки: квота на магазин, чтобы чужие 99% не вытеснили мой магазин
        mine = []
        for _sid in sorted(sel_set):
            mine += build_deals(c, [_sid], 60)
        mine.sort(key=lambda d: -d["pct"])
        mine = mine[:BOOT_DEALS // 2]
        seen = {(d["store"], d["plu"]) for d in mine}
        room = max(0, BOOT_DEALS - len(mine))
        city = build_deals(c, scan_ids, BOOT_DEALS) if room else []
        deals = mine + [d for d in city if (d["store"], d["plu"]) not in seen][:room]
        for _i, _d in enumerate(deals, 1):
            _d["id"] = f"d{_i}"

        until = int(u["active_until"] or 0)
        bal = c.execute("""SELECT COALESCE(SUM(amount),0) s FROM balance_ledger
                           WHERE user_id=?""", (uid,)).fetchone()["s"]
        return {
            "ok": True, "ts": now(),
            "stores": keep, "deals": deals,
            "selected": selected, "radar": radar_of(c, uid), "views": views_of(c, uid),
            "user": {
                "name": u["full_name"] or u["username"] or "Пользователь",
                "role": role_of(c, uid),
                "tariff": tar["name"], "maxStores": tar["maxStores"], "maxRadars": tar["maxRadars"],
                "until": until * 1000, "active": True,
                "seeker": max(40, int(u["seeker_pct"] or u["threshold_pct"] or 50)),
                "radarPct": int(u["radar_pct"] or 5),
                "radius": radius, "geo": geo, "cats": cats_of(u),
                "muted": bool(u["is_mute"] or u["is_muted"]),
                "balance": int(bal or 0),
                "refCode": f"ref_{uid}",
                "storesChangeAt": int(u["last_stores_change"] or 0) * 1000,
            },
        }
    finally:
        c.close()


@app.get("/api/cities")
def cities(ctx: dict = Depends(auth)):
    c = conn()
    try:
        rows = c.execute("""SELECT CASE WHEN city LIKE 'Московская%' THEN 'Московская область' ELSE city END cty,
                            COUNT(*) n, AVG(lat) lat, AVG(lon) lon
                            FROM stores WHERE status IN ('active','expected','alarm')
                            AND city IS NOT NULL AND city != ''
                            GROUP BY cty ORDER BY n DESC LIMIT 1500""").fetchall()
        return {"ok": True, "cities": [
            {"city": r["cty"], "n": r["n"], "lat": round(r["lat"], 5), "lon": round(r["lon"], 5)}
            for r in rows]}
    finally:
        c.close()


@app.get("/api/stores")
def stores_bbox(ctx: dict = Depends(auth), s: float = 0, w: float = 0, n: float = 0, e: float = 0,
                chain: str = "all", limit: int = 400):
    c = conn()
    try:
        rows = c.execute("""SELECT store_id,address,city,district,lon,lat,status,network,store_type
                            FROM stores WHERE status IN ('active','expected','alarm')
                            AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? LIMIT ?""",
                         (min(s, n), max(s, n), min(w, e), max(w, e), max(1, min(limit, 900)))).fetchall()
        out = [pack_store(r) for r in rows]
        if chain in ("x5", "mg"):
            out = [x for x in out if x["chain"] == chain]
        return {"ok": True, "stores": out}
    finally:
        c.close()


@app.get("/api/deal/{plu}")
def deal_card(plu: str, ctx: dict = Depends(auth), store: str = ""):
    uid = ctx["uid"]
    c = conn()
    try:
        sids = [r["store_id"] for r in
                c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))]
        if store:
            sids = [store]
        if not sids:
            raise HTTPException(404, "нет выбранных магазинов")
        ph = ",".join("?" * len(sids))
        r = c.execute(f"""SELECT p.store_id,p.plu,p.regular,p.price,p.discount_pct,p.stock,
                                 p.promo_type,p.ts,pr.name,pr.category_name,s.address,s.lon,s.lat
                          FROM prices p JOIN stores s ON s.store_id=p.store_id
                          LEFT JOIN products pr ON pr.plu=p.plu
                          WHERE p.plu=? AND p.store_id IN ({ph})
                          ORDER BY p.ts DESC LIMIT 1""", (plu, *sids)).fetchone()
        if not r:
            raise HTTPException(404, "товар не найден")
        hist = [{"t": int(x["ts"]) * 1000, "p": round(float(x["price"]), 2),
                 "r": round(float(x["regular"] or 0), 2)}
                for x in c.execute("""SELECT ts,price,regular FROM prices
                    WHERE store_id=? AND plu=? AND ts>=? ORDER BY ts ASC""",
                                   (r["store_id"], plu, now() - 21 * DAY))]
        b = c.execute("SELECT baseline_price FROM baselines WHERE store_id=? AND plu=?",
                      (r["store_id"], plu)).fetchone()
        base = float(b["baseline_price"]) if b else float(r["regular"] or 0)
        cat = cat_index(r["category_name"])
        return {"ok": True, "deal": {
            "store": r["store_id"], "plu": plu, "name": r["name"] or plu,
            "cat": cat, "emo": product_emo(r["name"], cat),
            "regular": round(float(r["regular"] or 0), 2), "price": round(float(r["price"]), 2),
            "pct": int(round(float(r["discount_pct"] or 0))),
            "stock": int(r["stock"] or 0), "baseline": round(base, 2),
            "susp": base > 0 and float(r["regular"] or 0) > base * 1.03,
            "address": r["address"], "lat": r["lat"], "lon": r["lon"],
            "card": (r["promo_type"] or "") == "card",
            "ts": int(r["ts"]) * 1000, "hist": hist[-24:],
        }}
    finally:
        c.close()


@app.post("/api/prefs")
def set_prefs(p: Prefs, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        touch_user(c, ctx)
        if p.radius is not None:
            sset(c, f"uradius:{uid}", p.radius)
        if p.lat is not None and p.lon is not None:
            sset(c, f"ugeo:{uid}", f"{p.lon},{p.lat}")
        if p.threshold is not None:
            c.execute("UPDATE users SET seeker_pct=?, threshold_pct=? WHERE user_id=?",
                      (p.threshold, p.threshold, uid))
        if p.radarPct is not None:
            c.execute("UPDATE users SET radar_pct=? WHERE user_id=?", (p.radarPct, uid))
        if p.cats is not None:
            names = [CATS[i] for i in p.cats if 0 <= i < len(CATS)]
            c.execute("UPDATE users SET cats_on=? WHERE user_id=?",
                      (",".join(names) if names else "!", uid))
        if p.muted is not None:
            c.execute("UPDATE users SET is_mute=?, is_muted=? WHERE user_id=?",
                      (int(p.muted), int(p.muted), uid))
        c.commit()
        return {"ok": True}
    finally:
        c.close()


@app.post("/api/stores/select")
def store_select(s: StoreSel, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        u = touch_user(c, ctx)
        tar = tariff_of(c, u)
        row = c.execute("SELECT store_id,status,lat,lon FROM stores WHERE store_id=?", (s.id,)).fetchone()
        if not row:
            raise HTTPException(404, "магазин не найден")
        has = c.execute("SELECT 1 FROM user_stores WHERE user_id=? AND store_id=?",
                        (uid, s.id)).fetchone()
        if s.on:
            if has:
                return {"ok": True, "already": True}
            pt = _user_point(c, uid, u, geo_of(c, uid))
            radius = radius_of(c, uid)
            if pt and row["lat"] is not None and haversine(pt[1], pt[0], row["lon"], row["lat"]) > radius:
                raise HTTPException(409, f"магазин дальше {radius} км от вашей точки — сдвиньте точку или уменьшите радиус")
            n = c.execute("SELECT COUNT(*) n FROM user_stores WHERE user_id=?", (uid,)).fetchone()["n"]
            if n >= tar["maxStores"]:
                raise HTTPException(409, f"лимит тарифа: {tar['maxStores']} магазинов")
            c.execute("INSERT OR IGNORE INTO user_stores (user_id,store_id) VALUES(?,?)", (uid, s.id))
            if row["status"] == "expected":
                c.execute("UPDATE stores SET status='active' WHERE store_id=?", (s.id,))
        else:
            if not has:
                return {"ok": True, "already": True}
            last = int(u["last_stores_change"] or 0)
            if now() - last < DAY:
                nxt = time.strftime("%d.%m %H:%M", time.localtime(last + DAY))
                raise HTTPException(429, f"убирать магазин можно раз в 24 ч. Следующее: {nxt}")
            c.execute("DELETE FROM user_stores WHERE user_id=? AND store_id=?", (uid, s.id))
            c.execute("UPDATE users SET last_stores_change=? WHERE user_id=?", (now(), uid))
            left = c.execute("SELECT COUNT(*) n FROM user_stores WHERE store_id=?", (s.id,)).fetchone()["n"]
            if not left and row["status"] == "active":
                c.execute("UPDATE stores SET status='expected' WHERE store_id=?", (s.id,))
        c.commit()
        return {"ok": True}
    finally:
        c.close()


@app.post("/api/stores/bulk")
def store_bulk(b: StoreBulk, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        u = touch_user(c, ctx)
        tar = tariff_of(c, u)
        if b.mode == "clear":
            last = int(u["last_stores_change"] or 0)
            if now() - last < DAY:
                raise HTTPException(429, "убирать магазины можно раз в 24 ч")
            c.execute("DELETE FROM user_stores WHERE user_id=?", (uid,))
            c.execute("UPDATE users SET last_stores_change=? WHERE user_id=?", (now(), uid))
            c.commit()
            return {"ok": True, "removed": True}
        have = {r["store_id"] for r in
                c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))}
        room = max(0, tar["maxStores"] - len(have))
        pt = _user_point(c, uid, u, geo_of(c, uid))
        radius = radius_of(c, uid)
        far = set()
        if pt and b.ids:
            ph = ",".join("?" * len(b.ids))
            for r in c.execute(f"SELECT store_id,lat,lon FROM stores WHERE store_id IN ({ph})", tuple(b.ids)):
                if r["lat"] is not None and haversine(pt[1], pt[0], r["lon"], r["lat"]) > radius:
                    far.add(r["store_id"])
        added = 0
        for sid in b.ids:
            if added >= room:
                break
            if sid in have or sid in far:
                continue
            if not c.execute("SELECT 1 FROM stores WHERE store_id=?", (sid,)).fetchone():
                continue
            c.execute("INSERT OR IGNORE INTO user_stores (user_id,store_id) VALUES(?,?)", (uid, sid))
            have.add(sid)
            added += 1
        c.commit()
        return {"ok": True, "added": added, "room": room}
    finally:
        c.close()


@app.post("/api/radar")
def radar_upsert(r: RadarIn, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        u = touch_user(c, ctx)
        tar = tariff_of(c, u)
        if r.order:
            for i, rid in enumerate(r.order):
                c.execute("UPDATE radar SET sort=? WHERE id=? AND user_id=?", (i, rid, uid))
            c.commit()
            return {"ok": True, "reordered": len(r.order)}
        if r.id:
            row = c.execute("SELECT * FROM radar WHERE id=? AND user_id=?", (r.id, uid)).fetchone()
            if not row:
                raise HTTPException(404, "позиция не найдена")
            if r.on is not None:
                c.execute("UPDATE radar SET enabled=? WHERE id=? AND user_id=?", (int(r.on), r.id, uid))
            if r.pct is not None:
                c.execute("UPDATE radar SET pct=? WHERE id=? AND user_id=?", (r.pct, r.id, uid))
            c.commit()
            return {"ok": True, "id": r.id}
        q = (r.q or "").strip()
        if not q:
            raise HTTPException(400, "пустой запрос")
        n = c.execute("SELECT COUNT(*) n FROM radar WHERE user_id=?", (uid,)).fetchone()["n"]
        if n >= tar["maxRadars"]:
            raise HTTPException(409, f"лимит радаров: {tar['maxRadars']}")
        key = q.lower()
        if c.execute("SELECT 1 FROM radar WHERE user_id=? AND query=?", (uid, key)).fetchone():
            raise HTTPException(409, "уже на радаре")
        pos = c.execute("SELECT COALESCE(MAX(sort),0)+1 s FROM radar WHERE user_id=?", (uid,)).fetchone()["s"]
        cur = c.execute("""INSERT INTO radar (user_id,query,enabled,plu,pct,sort)
                           VALUES(?,?,?,?,?,?)""",
                        (uid, key, 1, r.plu or "", r.pct or int(u["radar_pct"] or 5), pos))
        c.commit()
        return {"ok": True, "id": str(cur.lastrowid)}
    finally:
        c.close()


@app.delete("/api/radar/{rid}")
def radar_del(rid: str, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        row = c.execute("SELECT * FROM radar WHERE id=? AND user_id=?", (rid, uid)).fetchone()
        if not row:
            raise HTTPException(404, "позиция не найдена")
        c.execute("DELETE FROM radar WHERE id=? AND user_id=?", (rid, uid))
        c.commit()
        return {"ok": True, "restore": {"q": row["query"], "plu": row["plu"],
                                        "pct": row["pct"], "on": bool(row["enabled"])}}
    finally:
        c.close()


@app.post("/api/views")
def view_save(v: ViewIn, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        vs = views_of(c, uid)
        if v.id:
            vs = [x for x in vs if x.get("id") != v.id]
        item = {"id": v.id or f"v{now()}", "n": v.n[:28], "f": v.f, "min": max(40, v.min)}
        vs.append(item)
        sset(c, f"uviews:{uid}", json.dumps(vs[-12:], ensure_ascii=False))
        c.commit()
        return {"ok": True, "view": item}
    finally:
        c.close()


@app.delete("/api/views/{vid}")
def view_del(vid: str, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        vs = views_of(c, uid)
        gone = next((x for x in vs if x.get("id") == vid), None)
        vs = [x for x in vs if x.get("id") != vid]
        sset(c, f"uviews:{uid}", json.dumps(vs, ensure_ascii=False))
        c.commit()
        return {"ok": True, "restore": gone}
    finally:
        c.close()


@app.post("/api/report")
def report(r: Report, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    txt = (r.text or "").strip()[:1000]
    if not txt:
        raise HTTPException(400, "опиши проблему")
    c = conn(True)
    try:
        n = c.execute("""SELECT COUNT(*) n FROM user_errors
                         WHERE user_id=? AND source='user' AND created_at>=?""",
                      (uid, now() - DAY)).fetchone()["n"]
        if n >= 10:
            raise HTTPException(429, "лимит 10 обращений о цене в сутки")
        name = ""
        if r.plu:
            p = c.execute("SELECT name FROM products WHERE plu=?", (r.plu,)).fetchone()
            name = p["name"] if p else ""
        cur = c.execute("""INSERT INTO user_errors
            (user_id,store_id,plu,name,text,source,status,created_at)
            VALUES(?,?,?,?,?, 'user','open',?)""", (uid, r.store, r.plu, name, txt, now()))
        c.execute("""INSERT INTO owner_alerts (ts,level,text,store_id,repeat_group,critical)
                     VALUES(?,?,?,?,?,0)""",
                  (now(), "info", f"⚠️ Ошибка цены от {uid}: {name or r.plu} — {txt[:120]}",
                   r.store, f"err:{cur.lastrowid}"))
        c.commit()
        return {"ok": True, "id": cur.lastrowid}
    finally:
        c.close()


@app.post("/api/ticket")
def ticket(t: Ticket, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    txt = (t.text or "").strip()[:1000]
    if not txt:
        raise HTTPException(400, "опиши проблему")
    c = conn(True)
    try:
        n = c.execute("SELECT COUNT(*) n FROM tickets WHERE user_id=? AND created_at>=?",
                      (uid, now() - DAY)).fetchone()["n"]
        if n >= 5:
            raise HTTPException(429, "лимит 5 обращений в сутки")
        cur = c.execute("INSERT INTO tickets (user_id,status,created_at) VALUES(?,'open',?)",
                        (uid, now()))
        c.execute("""INSERT INTO ticket_messages (ticket_id,sender_type,sender_id,text,ts)
                     VALUES(?,'user',?,?,?)""", (cur.lastrowid, uid, txt, now()))
        c.commit()
        return {"ok": True, "id": cur.lastrowid}
    finally:
        c.close()


@app.post("/api/refresh")
def refresh(r: Refresh, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    key = f"webrefresh:{uid}"
    c = conn(True)
    try:
        last = int(sget(c, key, "0") or 0)
        if now() - last < 20:
            raise HTTPException(429, "не чаще раза в 20 секунд")
        hm = time.strftime("%H:%M")
        if not ("08:00" <= hm <= "21:40"):
            raise HTTPException(409, "проверка работает с 08:00 до 21:40")
        sid = r.store
        if not sid:
            row = c.execute("""SELECT us.store_id FROM user_stores us
                               JOIN stores s ON s.store_id=us.store_id
                               WHERE us.user_id=? AND s.network='pyaterochka' LIMIT 1""", (uid,)).fetchone()
            sid = row["store_id"] if row else ""
        if not sid:
            raise HTTPException(409, "нет магазина для проверки")
        c.execute("""INSERT INTO task_queue (priority,task_type,payload_json,status,created_at)
                     VALUES(0,'refresh',?,'pending',?)""",
                  (json.dumps({"store_id": sid, "plus": [r.plu]}), now()))
        sset(c, key, now())
        c.commit()
        return {"ok": True, "store": sid, "eta": 15}
    finally:
        c.close()


@app.post("/api/sync")
def sync(s: Sync, ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn(True)
    try:
        ensure(c)
        u = touch_user(c, ctx)
        tar = tariff_of(c, u)
        if s.prefs:
            set_prefs(s.prefs, ctx)
        if s.views is not None:
            sset(c, f"uviews:{uid}", json.dumps(s.views[-12:], ensure_ascii=False))
        if s.selected is not None:
            have = {r["store_id"] for r in
                    c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))}
            want = set(s.selected)
            for sid in list(want - have)[:max(0, tar["maxStores"] - len(have))]:
                if c.execute("SELECT 1 FROM stores WHERE store_id=?", (sid,)).fetchone():
                    c.execute("INSERT OR IGNORE INTO user_stores (user_id,store_id) VALUES(?,?)", (uid, sid))
            if have - want and now() - int(u["last_stores_change"] or 0) >= DAY:
                for sid in have - want:
                    c.execute("DELETE FROM user_stores WHERE user_id=? AND store_id=?", (uid, sid))
                c.execute("UPDATE users SET last_stores_change=? WHERE user_id=?", (now(), uid))
        if s.radar is not None:
            c.execute("DELETE FROM radar WHERE user_id=?", (uid,))
            for i, r in enumerate(s.radar[:tar["maxRadars"]]):
                q = (r.get("q") or "").strip().lower()
                if not q:
                    continue
                c.execute("""INSERT OR IGNORE INTO radar (user_id,query,enabled,plu,pct,sort)
                             VALUES(?,?,?,?,?,?)""",
                          (uid, q, int(bool(r.get("on", True))), r.get("plu") or "",
                           int(r.get("pct") or 5), i))
        c.commit()
        return {"ok": True}
    finally:
        c.close()


@app.get("/api/stats")
def stats(ctx: dict = Depends(auth)):
    uid = ctx["uid"]
    c = conn()
    try:
        sids = [r["store_id"] for r in
                c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))]
        if not sids:
            return {"ok": True, "deals": 0, "saving": 0, "hot": 0, "stores": 0}
        ph = ",".join("?" * len(sids))
        r = c.execute(f"""WITH last AS (SELECT store_id,plu,MAX(ts) mts FROM prices
                            WHERE store_id IN ({ph}) GROUP BY store_id,plu)
            SELECT COUNT(*) n, COALESCE(SUM(p.regular-p.price),0) s,
                   SUM(CASE WHEN p.discount_pct>=90 THEN 1 ELSE 0 END) h
            FROM prices p JOIN last l ON l.store_id=p.store_id AND l.plu=p.plu AND l.mts=p.ts
            WHERE p.store_id IN ({ph}) AND p.regular>p.price AND p.stock>0""",
                      (*sids, *sids)).fetchone()
        return {"ok": True, "deals": r["n"], "saving": round(float(r["s"] or 0)),
                "hot": int(r["h"] or 0), "stores": len(sids)}
    finally:
        c.close()


@app.get("/")
def index():
    f = WEB / "index.html"
    if not f.exists():
        raise HTTPException(500, "webapp/index.html не найден")
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


@app.exception_handler(HTTPException)
def http_err(_: Request, e: HTTPException):
    return JSONResponse({"ok": False, "error": e.detail}, status_code=e.status_code)


@app.exception_handler(Exception)
def any_err(_: Request, e: Exception):
    return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}, status_code=500)


app.mount("/static", StaticFiles(directory=str(WEB)), name="static")
