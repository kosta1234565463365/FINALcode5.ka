# collector/magnit_daemon.py v1.0 — фоновый сбор Магнита: ротация, дедуп, санити остатков
from __future__ import annotations

import argparse
import os
import random
import signal
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"

PAUSE_MIN = 1.5
PAUSE_MAX = 2.5
BATCH = 10
PAGES = 2
CITY = ""
STOCK_SUSPECT = 500
EMPTY_ALARM = 3
EMPTY_BROKEN = 10
DEDUP_WINDOW = 3600
IDLE_SLEEP = 60

RUN = True


def _stop(sig, frm):
    global RUN
    RUN = False
    print(f"[signal {sig}] останавливаюсь после текущей точки", flush=True)


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def migrate(c):
    cols = [r[1] for r in c.execute("PRAGMA table_info(prices)")]
    if "stock_suspect" not in cols:
        c.execute("ALTER TABLE prices ADD COLUMN stock_suspect INTEGER DEFAULT 0")
        c.commit()
        log("миграция: prices.stock_suspect добавлена")
    cols = [r[1] for r in c.execute("PRAGMA table_info(stores)")]
    if "store_type" not in cols:
        c.execute("ALTER TABLE stores ADD COLUMN store_type TEXT DEFAULT ''")
        c.commit()
        log("миграция: stores.store_type добавлена")


def pick(c, batch, city):
    q = """SELECT store_id, COALESCE(store_type,'MM') st, COALESCE(empty_streak,0) es
           FROM stores WHERE network=?"""
    args = [NET]
    if city:
        q += " AND city=?"
        args.append(city)
    q += " ORDER BY COALESCE(last_ping,0) ASC LIMIT ?"
    args.append(batch)
    return [(r["store_id"], r["st"], r["es"]) for r in c.execute(q, args)]


def upsert_product(c, plu, name, now):
    if not plu or not name:
        return
    if c.execute("SELECT plu FROM products WHERE plu=?", (plu,)).fetchone():
        c.execute("UPDATE products SET name=?, last_seen_at=? WHERE plu=?", (name, now, plu))
    else:
        c.execute("""INSERT INTO products
            (plu, barcode, name, category_id, category_name, img_url, first_seen_at, last_seen_at)
            VALUES (?,?,?,?,?,?,?,?)""",
                  (plu, "", name, "", "Магнит", "", now, now))


def write_items(c, code, items, now):
    ins, skip, susp = 0, 0, 0
    for x in items:
        if not x["plu"] or x["price"] is None:
            continue
        stock = x["stock"]
        bad = 1 if isinstance(stock, (int, float)) and stock > STOCK_SUSPECT else 0
        susp += bad
        old = c.execute("""SELECT id FROM prices
            WHERE store_id=? AND plu=? AND price=? AND ts>? LIMIT 1""",
                        (code, x["plu"], x["price"], now - DEDUP_WINDOW)).fetchone()
        if old:
            skip += 1
            continue
        c.execute("""INSERT INTO prices
            (store_id, plu, regular, price, discount_pct, stock, source, promo_type, ts, stock_suspect)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (code, x["plu"], x["old_price"], x["price"], x["discount_pct"],
                   stock, "api", "card" if x["card_only"] else "promo", now, bad))
        upsert_product(c, x["plu"], x["name"], now)
        ins += 1
    return ins, skip, susp


def update_status(c, code, n_items, prev_es, now):
    if n_items == 0:
        es = prev_es + 1
        status = "broken" if es >= EMPTY_BROKEN else ("alarm" if es >= EMPTY_ALARM else "expected")
        c.execute("""UPDATE stores SET empty_streak=?, status=?, last_ping=?, last_seen_at=?,
                     last_error=? WHERE store_id=?""",
                  (es, status, now, now, f"пусто {es} раз", code))
        return es, status
    c.execute("""UPDATE stores SET empty_streak=0, status='active', last_ping=?,
                 last_seen_at=?, last_error='' WHERE store_id=?""", (now, now, code))
    return 0, "active"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default=CITY)
    p.add_argument("--batch", type=int, default=BATCH)
    p.add_argument("--pages", type=int, default=PAGES)
    p.add_argument("--once", action="store_true", help="один проход батча и выход")
    p.add_argument("--max-cycles", type=int, default=0)
    a = p.parse_args()

    c = conn()
    migrate(c)
    total = c.execute("SELECT COUNT(*) FROM stores WHERE network=?", (NET,)).fetchone()[0]
    log(f"=== MAGNIT DAEMON v1.0 === магазинов в базе: {total} | город={a.city or 'все'}")
    log(f"батч={a.batch} страниц={a.pages} пауза={PAUSE_MIN}-{PAUSE_MAX}с "
        f"санити_остаток>{STOCK_SUSPECT}")

    cycles = 0
    grand_ins = grand_susp = grand_empty = 0
    while RUN:
        stores = pick(c, a.batch, a.city)
        if not stores:
            log("магазинов нет — жду")
            time.sleep(IDLE_SLEEP)
            continue
        cycles += 1
        now = int(time.time())
        c_ins = c_skip = c_susp = c_empty = 0
        for code, stype, es in stores:
            if not RUN:
                break
            try:
                items = m.catalog_all(code, max_pages=a.pages, only_discount=True,
                                      sort="discount", store_type=stype)
            except Exception as e:
                log(f"{code} ошибка: {str(e)[:90]}")
                time.sleep(5)
                continue
            now = int(time.time())
            ins, skip, susp = write_items(c, code, items, now)
            new_es, status = update_status(c, code, len(items), es, now)
            c.commit()
            c_ins += ins
            c_skip += skip
            c_susp += susp
            if not items:
                c_empty += 1
            deep = sum(1 for x in items if (x["discount_pct"] or 0) >= 50)
            log(f"{code} [{stype}] акц={len(items)} глубоких={deep} "
                f"+цен={ins} дубл={skip} подозр={susp} → {status}")
            time.sleep(random.uniform(PAUSE_MIN, PAUSE_MAX))
        grand_ins += c_ins
        grand_susp += c_susp
        grand_empty += c_empty
        done = c.execute("""SELECT COUNT(*) FROM stores WHERE network=?
                            AND COALESCE(last_ping,0)>0""", (NET,)).fetchone()[0]
        log(f"--- цикл {cycles}: +цен={c_ins} дубл={c_skip} подозр={c_susp} "
            f"пустых={c_empty} | пройдено {done}/{total} | всего +цен={grand_ins}")
        if a.once or (a.max_cycles and cycles >= a.max_cycles):
            break
        time.sleep(random.uniform(3, 6))

    log(f"ИТОГ: циклов={cycles} +цен={grand_ins} подозрительных={grand_susp} "
        f"пустых точек={grand_empty}")
    c.close()


if __name__ == "__main__":
    main()
