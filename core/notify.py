# core/notify.py v2.5 CANON — квота на магазин и сеть + канон по названию для промо-бакетов X5
from datetime import datetime
from core import db
from core import config as cfg
from core.config import (MSK, ANTIDUP_DROP, RESTOCK_MIN, RESTOCK_DELTA,
                         MORNING_STOCK_MIN, OPEN_STOCK_MIN, MASS_SHARE, MASS_CRITICAL_PCT)

PER_STORE = 6
LOOKBACK_S = 86400

# классификатор: имя функции определяем один раз при импорте
try:
    import magnit_cats as _mc
    _CLASSIFY = None
    for _n in ("classify", "canon", "categorize", "guess", "category_of"):
        _f = getattr(_mc, _n, None)
        if callable(_f):
            _CLASSIFY = _f
            break
except Exception:
    _CLASSIFY = None


def _canon_of(name, cat):
    """X5 кладёт 622 позиции в промо-бакет «Пятёрочка» выручает!» — это не канон.
    Для таких товаров определяем канон по названию (Птичье молоко → Сладости)."""
    if cat and cat in cfg.ALL_CATS:
        return cat
    if _CLASSIFY and name:
        try:
            return _CLASSIFY(name) or cat
        except Exception:
            return cat
    return cat


def _hour(): return datetime.now(MSK).hour


def _cap():
    try:
        return max(1, int(db.sget("notify_cap", "30") or 30))
    except Exception:
        return 30


def _stop_hit(stop, name):
    return bool(stop) and any(w.strip().lower() in name.lower() for w in stop.split(",") if w.strip())


def _classify(regular, price, base, promo):
    """Возвращает (kind, tag, real_pct, base_used)."""
    pct_claim = round((1 - price / regular) * 100) if regular > 0 else 0
    if base and base > 0:
        if regular > base * 1.03:
            real = round((1 - price / base) * 100)
            return "suspicious", "⚠️ ПОДОЗРИТЕЛЬНАЯ СКИДКА", real, base
        if not promo and price < base * 0.90:
            real = round((1 - price / base) * 100)
            return "hidden", f"⚡️ СКРЫТЫЙ ОБВАЛ (-{real}%)", real, base
    return "real", f"🔥 СКИДКА -{pct_claim}%", pct_claim, regular


def _reg_price(r):
    """Магнит иногда не отдаёт oldPrice — восстанавливаем из процента."""
    price = float(r["price"] or 0)
    reg = float(r["regular"] or 0)
    pct = float(r["discount_pct"] or 0)
    if reg <= price and 0 < pct < 100 and price > 0:
        reg = round(price / (1 - pct / 100.0), 2)
    return reg, price


def _candidates(conn, sids, since, limit):
    if not sids:
        return []
    ph = ",".join("?" * len(sids))
    return conn.execute(f"""
        WITH last AS (SELECT store_id, plu, MAX(ts) mts FROM prices
                      WHERE store_id IN ({ph}) GROUP BY store_id, plu),
        ranked AS (
            SELECT p.store_id, p.plu, p.regular, p.price, p.discount_pct, p.stock,
                   p.promo_type, p.ts, pr.name, pr.category_name, pr.img_url, s.address,
                   ROW_NUMBER() OVER (PARTITION BY p.store_id
                                      ORDER BY p.discount_pct DESC, p.price ASC) rn
            FROM prices p
            JOIN last l ON l.store_id=p.store_id AND l.plu=p.plu AND l.mts=p.ts
            JOIN products pr ON pr.plu=p.plu
            JOIN stores s ON s.store_id=p.store_id
            WHERE p.store_id IN ({ph}) AND p.ts>?
              AND (p.stock IS NULL OR p.stock>0)
              AND COALESCE(p.stock_suspect,0)=0
              AND p.price>0 AND p.regular>p.price)
        SELECT store_id, plu, regular, price, discount_pct, stock, promo_type, ts,
               name, category_name, img_url, address
        FROM ranked WHERE rn<=?
        ORDER BY discount_pct DESC, price ASC
        LIMIT ?""", (*sids, *sids, since, PER_STORE, limit)).fetchall()


def _by_network(conn, sids):
    if not sids:
        return {}
    ph = ",".join("?" * len(sids))
    groups = {}
    for r in conn.execute(
            f"SELECT store_id, COALESCE(NULLIF(network,''),'pyaterochka') net "
            f"FROM stores WHERE store_id IN ({ph})", tuple(sids)):
        groups.setdefault(r["net"], []).append(r["store_id"])
    return groups


def _round_robin(rows):
    by = {}
    for r in rows:
        by.setdefault(r["store_id"], []).append(r)
    order = sorted(by, key=lambda s: -(by[s][0]["discount_pct"] or 0))
    out = []
    i = 0
    while True:
        hit = False
        for sid in order:
            lst = by[sid]
            if i < len(lst):
                out.append(lst[i]); hit = True
        if not hit:
            break
        i += 1
    return out


def _interleave(buckets):
    buckets = [b for b in buckets if b]
    buckets.sort(key=len)
    out = []
    i = 0
    while True:
        hit = False
        for b in buckets:
            if i < len(b):
                out.append(b[i]); hit = True
        if not hit:
            break
        i += 1
    return out


def _km(lat1, lon1, lat2, lon2):
    from math import radians, sin, cos, asin, sqrt
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = radians(lat2 - lat1), radians(lon2 - lon1)
    h = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(h))


def _radius_of(conn, uid):
    try:
        v = int(db.sget(f"uradius:{uid}", "3") or 3)
    except (TypeError, ValueError):
        v = 3
    return min(5, max(1, v))


def _user_point(conn, u):
    g = db.sget(f"ugeo:{u['user_id']}", "")
    if g:
        try:
            lon, lat = map(float, g.split(","))
            return lat, lon
        except Exception:
            pass
    city = (u["city"] or "").strip()
    if city:
        r = conn.execute("SELECT AVG(lat) la, AVG(lon) lo FROM stores WHERE city=? AND lat IS NOT NULL",
                         (city,)).fetchone()
        if r and r["la"] is not None:
            return r["la"], r["lo"]
    return None


def build_notifications(dry=False) -> int:
    hour = _hour()
    wave = "normal"
    cap = _cap()
    conn = db.get_conn()
    users = conn.execute("SELECT * FROM users WHERE role='user'").fetchall()
    added = 0
    for u in users:
        uid = u["user_id"]
        seeker = u["seeker_pct"] or u["threshold_pct"] or 50
        radpct = u["radar_pct"] or 5
        cats = db.cats_on(u)
        stop = u["stop_words"] or ""
        sids = [r["store_id"] for r in conn.execute(
            "SELECT store_id FROM user_stores WHERE user_id=?", (uid,))]
        if not sids:
            continue
        point = _user_point(conn, u)
        radius = _radius_of(conn, uid)
        coords = {}
        if point:
            ph = ",".join("?" * len(sids))
            coords = {r["store_id"]: (r["lat"], r["lon"]) for r in conn.execute(
                f"SELECT store_id,lat,lon FROM stores WHERE store_id IN ({ph})", tuple(sids))}
        since = db.now_ts() - LOOKBACK_S
        per_net = max(cap * 4, 120)
        buckets = []
        for net, nsids in _by_network(conn, sids).items():
            buckets.append(_round_robin(_candidates(conn, nsids, since, per_net)))
        rows = _interleave(buckets)
        radars = [r for r in db.list_radar(uid) if r["enabled"]]
        mine = 0
        for r in rows:
            if mine >= cap:
                break
            if point:
                ll = coords.get(r["store_id"])
                if ll and ll[0] is not None and _km(point[0], point[1], ll[0], ll[1]) > radius:
                    continue
            name, cat = r["name"] or "", r["category_name"] or ""
            if _stop_hit(stop, name):
                continue
            if cat and cats:
                canon = _canon_of(name, cat)
                if canon and canon not in cats:
                    continue
            reg, price = _reg_price(r)
            if reg <= price:
                continue
            stock = r["stock"] if r["stock"] is not None else 0
            b = db.get_baseline(r["store_id"], r["plu"])
            base = b["baseline_price"] if b else reg
            kind, tag, pct, base_used = _classify(reg, price, base, r["promo_type"])
            if dry:
                mine += 1
                added += 1
                continue
            old_deal = db.upsert_deal(r["store_id"], r["plu"], price, reg, stock, r["promo_type"] or "")
            if old_deal and stock > (old_deal["stock"] or 0) and (
                    stock >= RESTOCK_MIN or stock - (old_deal["stock"] or 0) > RESTOCK_DELTA):
                db.push_notification(uid, r["store_id"], r["address"], r["plu"], name, reg, price,
                                     pct, stock, 0, r["img_url"] or "",
                                     "📦 ПОПОЛНЕНИЕ ОСТАТКА", "restock")
                added += 1
                mine += 1
                continue
            if wave == "morning7":
                is_new = old_deal is None
                if not is_new and stock <= MORNING_STOCK_MIN:
                    continue
                tag = "🌅 НОВАЯ УТРЕННЯЯ СКИДКА" if is_new else "🌅 ВЧЕРАШНЯЯ СКИДКА"
            elif wave == "morning8":
                if stock < OPEN_STOCK_MIN:
                    db.set_deal_status(r["store_id"], r["plu"], "paused_stock")
                    continue
                tag = "❗ Скидка ещё актуальна"
            hit_radar = any((rd["query"] == r["plu"].lower() or rd["query"] in name.lower()) for rd in radars)
            if hit_radar and pct >= radpct:
                tag = f"🎯 РАДАР (-{pct}%)"
            elif not hit_radar and pct < seeker and kind != "hidden":
                continue
            dup = conn.execute("SELECT price FROM active_alerts WHERE user_id=? AND store_id=? AND plu=?",
                               (uid, r["store_id"], r["plu"])).fetchone()
            if dup and price >= dup["price"] * (1 - ANTIDUP_DROP) and wave == "normal":
                continue
            db.push_notification(uid, r["store_id"], r["address"], r["plu"], name, base_used, price,
                                 pct, stock, 0, r["img_url"] or "", tag, kind)
            conn.execute("INSERT OR REPLACE INTO active_alerts (user_id,store_id,plu,price,ts) VALUES(?,?,?,?,?)",
                         (uid, r["store_id"], r["plu"], price, db.now_ts()))
            conn.commit()
            added += 1
            mine += 1
    conn.close()
    if not dry:
        added += _mass_discount_alerts()
    return added


def _mass_discount_alerts() -> int:
    conn = db.get_conn()
    cities = [r["city"] for r in conn.execute("SELECT DISTINCT city FROM stores WHERE status='active'")]
    n = 0
    for city in cities:
        total = conn.execute("SELECT COUNT(*) c FROM stores WHERE city=? AND status='active'",
                             (city,)).fetchone()["c"]
        if total == 0:
            continue
        rows = conn.execute("""SELECT d.plu, d.price, pr.name, COUNT(DISTINCT d.store_id) cnt
            FROM deals d JOIN stores s ON s.store_id=d.store_id JOIN products pr ON pr.plu=d.plu
            WHERE s.city=? AND s.status='active' AND d.status='active'
            GROUP BY d.plu, d.price HAVING cnt > ?""", (city, total * MASS_SHARE)).fetchall()
        for r in rows:
            pct = 0
            d = conn.execute("SELECT regular,price FROM deals WHERE plu=? AND price=? LIMIT 1",
                             (r["plu"], r["price"])).fetchone()
            if d and d["regular"] > 0:
                pct = round((1 - d["price"] / d["regular"]) * 100)
            crit = 1 if pct >= MASS_CRITICAL_PCT else 0
            db.add_alert(f"🌊 Массовая скидка: {r['name']} — {r['price']:.0f}₽ в {r['cnt']} магазинах ({city})",
                         "critical" if crit else "info",
                         repeat_group=f"mass:{city}:{r['plu']}", critical=crit)
            n += 1
    conn.close()
    return n


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", dest="dry", action="store_true")
    a = ap.parse_args()
    print("=== NOTIFY v2.5 ===", flush=True)
    print(f"лимит: {_cap()} · квота/магазин: {PER_STORE} · окно: {LOOKBACK_S//3600}ч", flush=True)
    print(f"классификатор: {_CLASSIFY.__name__ if _CLASSIFY else 'НЕ НАЙДЕН'}", flush=True)
    print("Птичье молоко →", _canon_of("Конфеты Птичье молоко", "«Пятёрочка» выручает!"), flush=True)
    n = build_notifications(dry=True)
    print(f"DRY-RUN: было бы поставлено: {n}", flush=True)
    if not a.dry:
        print(f"ЗАПИСЬ: поставлено {build_notifications()}", flush=True)
