# collector/baselines.py v1.0 CANON — честная регулярная цена
# Основной: стабильность ±3% >=7 дней (>=3 наблюдения вне акции).
# Резерв: p80 (nearest-rank) за 21 день. Новинки (<3 наблюдений) — как есть.
from core import db
from core.config import STABLE_DAYS, STABLE_TOL, STABLE_MIN_OBS, P80_DAYS

def compute(store_id, plu, cur_reg, cur_price, promo=""):
    """Возвращает (base, method). Учитывает историю + текущее наблюдение."""
    now = db.now_ts()
    c = db.get_conn()
    rows7 = c.execute(
        "SELECT regular, price FROM prices WHERE store_id=? AND plu=? AND ts>=? AND regular>0",
        (store_id, plu, now - STABLE_DAYS * 86400)).fetchall()
    rows21 = c.execute(
        "SELECT regular FROM prices WHERE store_id=? AND plu=? AND ts>=? AND regular>0",
        (store_id, plu, now - P80_DAYS * 86400)).fetchall()
    c.close()
    stable = [r["regular"] for r in rows7 if abs(r["price"] - r["regular"]) < 0.01]
    if cur_reg > 0 and abs(cur_price - cur_reg) < 0.01 and not promo:
        stable.append(cur_reg)
    if len(stable) >= STABLE_MIN_OBS:
        mn, mx = min(stable), max(stable)
        if mx > 0 and (mx - mn) / mx <= STABLE_TOL:
            val = round(sum(stable) / len(stable), 2)
            db.set_baseline(store_id, plu, val, "stable_7d")
            return val, "stable_7d"
    pool = sorted([r["regular"] for r in rows21] + ([cur_reg] if cur_reg > 0 else []))
    if pool:
        val = round(pool[int(0.8 * (len(pool) - 1))], 2)
        db.set_baseline(store_id, plu, val, "p80_21d")
        return val, "p80_21d"
    return cur_reg, "current"

def value(store_id, plu, fallback):
    b = db.get_baseline(store_id, plu)
    return (b["baseline_price"], b["method"]) if b else (fallback, "current")

def recompute_all(limit=5000):
    """Ночной job 03:00: пересчёт баз по последним ценам."""
    c = db.get_conn()
    rows = c.execute("""SELECT p.store_id, p.plu, p.regular, p.price, p.promo_type
        FROM prices p WHERE p.ts=(SELECT MAX(ts) FROM prices x
        WHERE x.store_id=p.store_id AND x.plu=p.plu) LIMIT ?""", (limit,)).fetchall()
    c.close()
    n = 0
    for r in rows:
        compute(r["store_id"], r["plu"], r["regular"], r["price"], r["promo_type"] or "")
        n += 1
    return n
