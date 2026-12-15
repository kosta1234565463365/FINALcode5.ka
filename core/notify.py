# core/notify.py v2.4 CANON — квота на магазин И на сеть: X5 не вытесняется Магнитом
from datetime import datetime
from core import db
from core.config import (MSK, ANTIDUP_DROP, RESTOCK_MIN, RESTOCK_DELTA,
                         MORNING_STOCK_MIN, OPEN_STOCK_MIN, MASS_SHARE, MASS_CRITICAL_PCT)

PER_STORE = 6          # кандидатов с одного магазина
LOOKBACK_S = 86400     # окно наблюдения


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
    """Квота PER_STORE на магазин внутри переданного набора точек."""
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
    """Группируем точки пользователя по сети — каждой своя квота кандидатов."""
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
    """Чередуем магазины внутри одной сети."""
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
                out.append(lst[i])
                hit = True
        if not hit:
            break
        i += 1
    return out


def _interleave(buckets):
    """Чередуем сети: Магнит с −99% не занимает все места раньше X5 с −62%."""
    buckets = [b for b in buckets if b]
    buckets.sort(key=len)          # меньшая сеть идёт первой — её не задавят
    out = []
    i = 0
    while True:
        hit = False
        for b in buckets:
            if i < len(b):
                out.append(b[i])
                hit = True
        if not hit:
            break
        i += 1
    return out


def build_notifications(dry=False) -> int:
    hour = _hour()
    wave = "normal"  # расписание снято: утренних волн больше нет
    cap = _cap()
    conn = db.get_conn()
    users = conn.execute("SELECT * FROM users WHERE role='user' AND active_until>?", (db.now_ts(),)).fetchall()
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
            name, cat = r["name"] or "", r["category_name"] or ""
            if _stop_hit(stop, name):
                continue
            if cat and cats and cat not in cats:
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
            # пополнение остатка
            if old_deal and stock > (old_deal["stock"] or 0) and (
                    stock >= RESTOCK_MIN or stock - (old_deal["stock"] or 0) > RESTOCK_DELTA):
                db.push_notification(uid, r["store_id"], r["address"], r["plu"], name, reg, price,
                                     pct, stock, 0, r["img_url"] or "",
                                     "📦 ПОПОЛНЕНИЕ ОСТАТКА", "restock")
                added += 1
                mine += 1
                continue
            # утро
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
            # радар приоритетнее порога
            hit_radar = any((rd["query"] == r["plu"].lower() or rd["query"] in name.lower()) for rd in radars)
            if hit_radar and pct >= radpct:
                tag = f"🎯 РАДАР (-{pct}%)"
            elif not hit_radar and pct < seeker and kind != "hidden":
                continue
            # антидубль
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
    print("=== NOTIFY v2.4 ===", flush=True)
    print(f"лимит: {_cap()} · квота/магазин: {PER_STORE} · окно: {LOOKBACK_S//3600}ч · квота на сеть", flush=True)
    c = db.get_conn()
    for u in c.execute("SELECT user_id,role,active_until,seeker_pct FROM users"):
        sids = [r["store_id"] for r in c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (u["user_id"],))]
        ok = u["role"] == "user" and (u["active_until"] or 0) > db.now_ts()
        print(f"  {u['user_id']} role={u['role']:9} порог={u['seeker_pct']} точек={len(sids)} "
              f"→ {'✅ получит' if ok and sids else '❌'}", flush=True)
    c.close()
    n = build_notifications(dry=True)
    print(f"DRY-RUN: было бы поставлено: {n}", flush=True)
    if not a.dry:
        print(f"ЗАПИСЬ: поставлено {build_notifications()}", flush=True)
