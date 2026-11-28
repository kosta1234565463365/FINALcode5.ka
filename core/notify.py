# core/notify.py v2.0 CANON — генератор уведомлений после прохода парсера
from datetime import datetime
from core import db
from core.config import (MSK, ANTIDUP_DROP, RESTOCK_MIN, RESTOCK_DELTA,
                         MORNING_STOCK_MIN, OPEN_STOCK_MIN, MASS_SHARE, MASS_CRITICAL_PCT)

def _hour(): return datetime.now(MSK).hour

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

def build_notifications() -> int:
    hour = _hour()
    wave = "morning7" if hour == 7 else ("morning8" if hour == 8 else "normal")
    conn = db.get_conn()
    users = conn.execute("SELECT * FROM users WHERE role='user' AND active_until>?", (db.now_ts(),)).fetchall()
    added = 0
    for u in users:
        uid = u["user_id"]
        seeker = u["seeker_pct"] or u["threshold_pct"] or 50
        radpct = u["radar_pct"] or 5
        cats = db.cats_on(u)
        stop = u["stop_words"] or ""
        sids = [r["store_id"] for r in conn.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,))]
        if not sids: continue
        last = conn.execute("SELECT MAX(created_at) t FROM notifications WHERE user_id=?", (uid,)).fetchone()["t"] or 0
        rows = conn.execute("""SELECT p.store_id,p.plu,p.regular,p.price,p.discount_pct,p.stock,p.promo_type,p.ts,
                pr.name,pr.category_name,pr.img_url,s.address
            FROM prices p JOIN products pr ON pr.plu=p.plu JOIN stores s ON s.store_id=p.store_id
            WHERE p.store_id IN (%s) AND p.ts>? AND p.stock>0 AND p.regular>p.price
            ORDER BY p.ts DESC""" % ",".join("?"*len(sids)), (*sids, last)).fetchall()
        radars = [r for r in db.list_radar(uid) if r["enabled"]]
        for r in rows:
            name, cat = r["name"] or "", r["category_name"] or ""
            if _stop_hit(stop, name): continue
            if cat and cats and cat not in cats: continue
            b = db.get_baseline(r["store_id"], r["plu"])
            base = b["baseline_price"] if b else r["regular"]
            kind, tag, pct, base_used = _classify(r["regular"], r["price"], base, r["promo_type"])
            old_deal = db.upsert_deal(r["store_id"], r["plu"], r["price"], r["regular"], r["stock"], r["promo_type"] or "")
            # пополнение остатка
            if old_deal and r["stock"] > old_deal["stock"] and (r["stock"] >= RESTOCK_MIN or r["stock"] - old_deal["stock"] > RESTOCK_DELTA):
                db.push_notification(uid, r["store_id"], r["address"], r["plu"], name, r["regular"], r["price"],
                    pct, r["stock"], 0, r["img_url"] or "", "📦 ПОПОЛНЕНИЕ ОСТАТКА", "restock")
                added += 1
                continue
            # утро
            if wave == "morning7":
                is_new = old_deal is None
                if not is_new and r["stock"] <= MORNING_STOCK_MIN: continue
                tag = "🌅 НОВАЯ УТРЕННЯЯ СКИДКА" if is_new else "🌅 ВЧЕРАШНЯЯ СКИДКА"
            elif wave == "morning8":
                if r["stock"] < OPEN_STOCK_MIN:
                    db.set_deal_status(r["store_id"], r["plu"], "paused_stock"); continue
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
            if dup and r["price"] >= dup["price"] * (1 - ANTIDUP_DROP) and wave == "normal":
                continue
            db.push_notification(uid, r["store_id"], r["address"], r["plu"], name, base_used, r["price"],
                                 pct, r["stock"], 0, r["img_url"] or "", tag, kind)
            conn.execute("INSERT OR REPLACE INTO active_alerts (user_id,store_id,plu,price,ts) VALUES(?,?,?,?,?)",
                         (uid, r["store_id"], r["plu"], r["price"], db.now_ts()))
            conn.commit()
            added += 1
    conn.close()
    added += _mass_discount_alerts()
    return added

def _mass_discount_alerts() -> int:
    conn = db.get_conn()
    cities = [r["city"] for r in conn.execute("SELECT DISTINCT city FROM stores WHERE status='active'")]
    n = 0
    for city in cities:
        total = conn.execute("SELECT COUNT(*) c FROM stores WHERE city=? AND status='active'", (city,)).fetchone()["c"]
        if total == 0: continue
        rows = conn.execute("""SELECT d.plu, d.price, pr.name, COUNT(DISTINCT d.store_id) cnt
            FROM deals d JOIN stores s ON s.store_id=d.store_id JOIN products pr ON pr.plu=d.plu
            WHERE s.city=? AND s.status='active' AND d.status='active'
            GROUP BY d.plu, d.price HAVING cnt > ?""", (city, total * MASS_SHARE)).fetchall()
        for r in rows:
            pct = 0
            d = conn.execute("SELECT regular,price FROM deals WHERE plu=? AND price=? LIMIT 1", (r["plu"], r["price"])).fetchone()
            if d and d["regular"] > 0: pct = round((1 - d["price"] / d["regular"]) * 100)
            crit = 1 if pct >= MASS_CRITICAL_PCT else 0
            db.add_alert(f"🌊 Массовая скидка: {r['name']} — {r['price']:.0f}₽ в {r['cnt']} магазинах ({city})",
                         "critical" if crit else "info", repeat_group=f"mass:{city}:{r['plu']}", critical=crit)
            n += 1
    conn.close(); return n
