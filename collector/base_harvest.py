# collector/base_harvest.py v1.0 — суточные наблюдения БЕЗ акции для stable_7d (Магнит)
from __future__ import annotations

import argparse
import os
import random
import signal
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m
from core import db, baselines
from core.config import MSK

try:
    import magnit_cats as cats
except Exception:
    cats = None
try:
    import magnit_food as food
except Exception:
    food = None

NET = "magnit"
STOCK_SUSPECT = 500
RUN = True


def _stop(sig, frm):
    global RUN
    RUN = False
    log(f"[signal {sig}] останавливаюсь после текущей точки")


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def log(msg):
    print(time.strftime("%H:%M:%S ") + str(msg), flush=True)


def day_start():
    n = datetime.now(MSK)
    return int(datetime(n.year, n.month, n.day, tzinfo=MSK).timestamp())


def migrate():
    c = db.get_conn()
    cols = [r["name"] for r in c.execute("PRAGMA table_info(prices)")]
    for col, decl in (("stock_suspect", "INTEGER DEFAULT 0"), ("in_food", "INTEGER DEFAULT -1")):
        if col not in cols:
            c.execute(f"ALTER TABLE prices ADD COLUMN {col} {decl}")
            log(f"миграция: prices.{col}")
    cols = [r["name"] for r in c.execute("PRAGMA table_info(stores)")]
    if "store_type" not in cols:
        c.execute("ALTER TABLE stores ADD COLUMN store_type TEXT DEFAULT ''")
        log("миграция: stores.store_type")
    c.execute("CREATE INDEX IF NOT EXISTS idx_prices_src ON prices(store_id,plu,source,ts)")
    c.commit()
    c.close()


def pick(a):
    c = db.get_conn()
    if a.codes:
        ids = [x.strip() for x in a.codes.split(",") if x.strip()]
        rows = c.execute("""SELECT store_id, COALESCE(NULLIF(store_type,''),'MM') st, city, address
            FROM stores WHERE network=? AND store_id IN (%s)""" % ",".join("?" * len(ids)),
                         (NET, *ids)).fetchall()
    elif a.all:
        q = """SELECT store_id, COALESCE(NULLIF(store_type,''),'MM') st, city, address
               FROM stores WHERE network=? AND status IN ('active','expected')"""
        args = [NET]
        if a.city:
            q += " AND city=?"
            args.append(a.city)
        rows = c.execute(q, args).fetchall()
    else:
        q = """SELECT DISTINCT s.store_id, COALESCE(NULLIF(s.store_type,''),'MM') st, s.city, s.address
               FROM stores s JOIN user_stores us ON us.store_id=s.store_id
               WHERE s.network=? AND s.status IN ('active','expected')"""
        args = [NET]
        if a.city:
            q += " AND s.city=?"
            args.append(a.city)
        rows = c.execute(q, args).fetchall()
    c.close()
    out = [dict(r) for r in rows]
    out.sort(key=lambda r: int(db.sget("base_ts:" + r["store_id"], "0") or 0))
    return out[:a.stores] if a.stores else out


def upsert_product(c, plu, name, now):
    if not plu or not name:
        return
    cat = (cats.category_of(name) if cats else "") or "Сезонные и прочие"
    c.execute("""INSERT INTO products (plu,name,category_name,img_url,first_seen_at,last_seen_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(plu) DO UPDATE SET
        name=excluded.name,
        category_name=excluded.category_name,
        last_seen_at=excluded.last_seen_at""",
              (plu, name, cat, "", now, now))


def observe(c, code, items, ds, now):
    """Пишем ОДНУ строку в сутки на пару, только для не-акционных позиций."""
    ins, dup, promo, edible = 0, 0, 0, 0
    plus = []
    for x in items:
        plu, price = x["plu"], x["price"]
        if not plu or price is None or price <= 0:
            continue
        upsert_product(c, plu, x["name"], now)
        if x["is_promo"] or (x["old_price"] and x["old_price"] > price + 0.01):
            promo += 1
            continue
        old = c.execute("""SELECT id FROM prices
            WHERE store_id=? AND plu=? AND source='base' AND ts>=? LIMIT 1""",
                        (code, plu, ds)).fetchone()
        if old:
            dup += 1
            continue
        stock = x["stock"]
        bad = 1 if isinstance(stock, (int, float)) and stock > STOCK_SUSPECT else 0
        f = food.classify(x["name"]) if food else -1
        if f == 1:
            edible += 1
        c.execute("""INSERT INTO prices
            (store_id,plu,regular,price,discount_pct,stock,source,promo_type,ts,stock_suspect,in_food)
            VALUES(?,?,?,?,?,?,?,'',?,?,?)""",
                  (code, plu, price, price, 0, stock if stock is not None else 0,
                   "base", now, bad, f))
        ins += 1
        plus.append(plu)
    c.commit()
    return ins, dup, promo, edible, plus


def scan(code, stype, max_pages, max_items):
    out, seen, offset, pages = [], set(), 0, 0
    while pages < max_pages and RUN:
        res = m.catalog(code, offset=offset, sort="price", order="asc",
                        only_discount=False, store_type=stype)
        items, pg = res["items"], res["pagination"]
        pages += 1
        if not items:
            break
        for it in items:
            if it["plu"] and it["plu"] not in seen:
                seen.add(it["plu"])
                out.append(it)
        if max_items and len(out) >= max_items:
            break
        if not pg.get("hasMore"):
            break
        offset = pg.get("nextOffset") or (offset + m.MAX_LIMIT)
        m._pause()
    return out, pages


def recompute(plus):
    n = 0
    for plu in plus:
        try:
            r = db.last_price_batch = None
        except Exception:
            pass
    return n


def run_once(a):
    migrate()
    stores = pick(a)
    ds, now = day_start(), db.now_ts()
    log(f"=== BASE HARVEST v1.0 === точек: {len(stores)} | "
        f"режим={'ВСЕ' if a.all else 'выбранные пользователями'} | страниц≤{a.pages}")
    if not stores:
        log("точек нет — нечего наблюдать")
        return
    g_ins = g_dup = g_promo = g_pages = g_base = 0
    for s in stores:
        if not RUN:
            break
        code, stype = s["store_id"], s["st"]
        try:
            items, pages = scan(code, stype, a.pages, a.max_items)
        except Exception as e:
            log(f"{code} ошибка сбора: {str(e)[:90]}")
            time.sleep(5)
            continue
        c = db.get_conn()
        ins, dup, promo, edible, plus = observe(c, code, items, ds, now)
        c.close()
        nb = 0
        for plu in plus:
            try:
                r = db.last_price(code, plu)
                if r:
                    baselines.compute(code, plu, r["regular"], r["price"], r["promo_type"] or "")
                    nb += 1
            except Exception as e:
                log(f"{code}/{plu} baseline: {str(e)[:60]}")
        db.sset("base_ts:" + code, str(now))
        g_ins += ins
        g_dup += dup
        g_promo += promo
        g_pages += pages
        g_base += nb
        log(f"{code} [{stype}] стр={pages} товар={len(items)} "
            f"+наблюд={ins} уже_были={dup} акционных={promo} еда={edible} баз={nb}")
        time.sleep(random.uniform(1.5, 2.5))
    c = db.get_conn()
    tot = c.execute("SELECT COUNT(*) c FROM prices WHERE source='base'").fetchone()["c"]
    meth = {r["method"]: r["c"] for r in c.execute(
        "SELECT method, COUNT(*) c FROM baselines GROUP BY method")}
    c.close()
    log(f"ИТОГ: +наблюдений={g_ins} дублей={g_dup} акционных={g_promo} "
        f"страниц={g_pages} баз пересчитано={g_base}")
    log(f"всего base-строк в БД: {tot} | методы базлайнов: {meth}")
    log("stable_7d включится, когда у пары наберётся 3 суточных наблюдения (±3%)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="")
    p.add_argument("--codes", default="")
    p.add_argument("--stores", type=int, default=0)
    p.add_argument("--pages", type=int, default=80)
    p.add_argument("--max-items", dest="max_items", type=int, default=4000)
    p.add_argument("--all", action="store_true", help="все точки Магнита, не только выбранные")
    p.add_argument("--loop", action="store_true")
    p.add_argument("--hour", type=int, default=4, help="час суточного запуска в режиме --loop")
    a = p.parse_args()
    if not a.loop:
        run_once(a)
        return
    last = ""
    log(f"=== BASE HARVEST loop: раз в сутки в {a.hour:02d}:xx ===")
    while RUN:
        now = datetime.now(MSK)
        day = now.strftime("%Y-%m-%d")
        if now.hour >= a.hour and last != day:
            last = day
            try:
                run_once(a)
            except Exception as e:
                log(f"цикл упал: {str(e)[:120]}")
        time.sleep(60)


if __name__ == "__main__":
    main()
