# collector/magnit_runner.py v5.0 — Магнит: город, ротация, дедуп, типы
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"
DEDUP_WINDOW = 3600


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def frange(lo, hi, step):
    out, v, g = [], lo, 0
    while v <= hi + 1e-9 and g < 400:
        out.append(round(v, 6))
        v += step
        g += 1
    return out


def upsert_product(c, plu, name, now, category="Магнит", img=""):
    if not plu or not name:
        return 0
    if c.execute("SELECT plu FROM products WHERE plu=?", (plu,)).fetchone():
        c.execute("UPDATE products SET name=?, last_seen_at=? WHERE plu=?", (name, now, plu))
    else:
        c.execute("""INSERT INTO products
            (plu, barcode, name, category_id, category_name, img_url, first_seen_at, last_seen_at)
            VALUES (?,?,?,?,?,?,?,?)""", (plu, "", name, "", category, img, now, now))
    return 1


def pick_stores(c, city, limit, codes=None):
    if codes:
        return [(x.strip(), "MM") for x in codes.split(",") if x.strip()]
    q = """SELECT store_id, COALESCE(store_type,'MM') st FROM stores
           WHERE network=?"""
    args = [NET]
    if city:
        q += " AND city=?"
        args.append(city)
    q += " ORDER BY COALESCE(last_ping,0) ASC LIMIT ?"
    args.append(limit)
    return [(r["store_id"], r["st"]) for r in c.execute(q, args)]


def cmd_scan(a):
    c = conn()
    stores = pick_stores(c, a.city, a.stores, a.codes)
    print(f"город={a.city or 'любой'} | магазинов: {len(stores)}", flush=True)
    print(f"очередь: {[s[0] for s in stores]}", flush=True)
    if not stores:
        print("⚠️ магазинов нет", flush=True)
        return
    now = int(time.time())
    tot_new, tot_skip, deep = 0, 0, 0
    for code, stype in stores:
        items = m.catalog_all(code, max_pages=a.pages, only_discount=True,
                              sort="discount", store_type=stype)
        d = [x for x in items if (x["discount_pct"] or 0) >= a.min_pct]
        print(f"\n{code} [{stype}]: акционных {len(items)} | >= {a.min_pct}%: {len(d)}", flush=True)
        for x in d[:3]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['name'][:36]}", flush=True)
        deep += len(d)
        if a.write:
            ins, skip = 0, 0
            for x in items:
                if not x["plu"] or x["price"] is None:
                    continue
                old = c.execute("""SELECT id FROM prices
                    WHERE store_id=? AND plu=? AND price=? AND ts>?
                    LIMIT 1""", (code, x["plu"], x["price"], now - DEDUP_WINDOW)).fetchone()
                if old:
                    skip += 1
                    continue
                c.execute("""INSERT INTO prices
                    (store_id, plu, regular, price, discount_pct, stock, source, promo_type, ts)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                          (code, x["plu"], x["old_price"], x["price"], x["discount_pct"],
                           x["stock"], a.source, "card" if x["card_only"] else a.promo_type, now))
                ins += 1
                upsert_product(c, x["plu"], x["name"], now)
            c.execute("UPDATE stores SET last_seen_at=?, last_ping=? WHERE store_id=?",
                      (now, now, code))
            c.commit()
            print(f"  новых: {ins} | пропущено дублей: {skip}", flush=True)
            tot_new += ins
            tot_skip += skip
        m._pause()
    print("\n" + "=" * 46, flush=True)
    print(f"новых цен: {tot_new} | дублей пропущено: {tot_skip} | глубоких: {deep}", flush=True)
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)
    c.close()


def cmd_dedupe(a):
    c = conn()
    before = c.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    q = """DELETE FROM prices WHERE id NOT IN (
             SELECT MIN(id) FROM prices
             GROUP BY store_id, plu, price, COALESCE(regular,0),
                      COALESCE(stock,0), ts/3600)"""
    if a.write:
        c.execute(q)
        c.commit()
    else:
        n = c.execute("""SELECT COUNT(*) FROM (
            SELECT store_id, plu, price, COALESCE(regular,0) r,
                   COALESCE(stock,0) s, ts/3600 h, COUNT(*) k
            FROM prices GROUP BY store_id, plu, price, r, s, h HAVING k>1)""").fetchone()[0]
        print(f"групп с дублями: {n}", flush=True)
    after = c.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    print(f"цен было: {before} | стало: {after} | удалено: {before-after}", flush=True)
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)
    c.close()


def cmd_import(a):
    c = conn()
    print(f"обход {a.lat_min}–{a.lat_max} / {a.lon_min}–{a.lon_max} шаг {a.step}", flush=True)
    found = m.stores_grid(a.lat_min, a.lat_max, a.lon_min, a.lon_max,
                          step=a.step, verbose=True)
    print(f"найдено: {len(found)}", flush=True)
    now = int(time.time())
    new = 0
    for code, raw in found.items():
        if c.execute("SELECT 1 FROM stores WHERE store_id=?", (code,)).fetchone():
            continue
        s = m.normalize_store(code, raw)
        if a.write:
            c.execute("""INSERT INTO stores
                (store_id, sap_code, network, city, district, address, lon, lat,
                 status, created_at, last_seen_at, store_type)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (code, code, NET, a.city, a.district or "", s["address"],
                       s["lon"], s["lat"], "expected", now, now, s["store_type"]))
            c.commit()
        new += 1
    print(f"{'добавлено' if a.write else 'к добавлению'}: {new}", flush=True)
    c.close()


def cmd_stats(a):
    c = conn()
    print("МАГНИТ В БД:", flush=True)
    for r in c.execute("SELECT city, COUNT(*) n FROM stores WHERE network=? GROUP BY city", (NET,)):
        print(f"  {r['city']}: {r['n']}", flush=True)
    n = c.execute("""SELECT COUNT(*) FROM prices p JOIN stores s ON s.store_id=p.store_id
                     WHERE s.network=?""", (NET,)).fetchone()[0]
    u = c.execute("""SELECT COUNT(*) FROM (SELECT DISTINCT p.store_id, p.plu
                     FROM prices p JOIN stores s ON s.store_id=p.store_id
                     WHERE s.network=?)""", (NET,)).fetchone()[0]
    print(f"\n  цен: {n} | уникальных пар магазин+товар: {u}", flush=True)
    print(f"  названий: {c.execute(chr(39).join(['SELECT COUNT(*) FROM products WHERE category_name=', 'Магнит', ''])).fetchone()[0]}", flush=True)
    print("\nТОП-5 (без дублей):", flush=True)
    for r in c.execute("""SELECT p.store_id, p.plu, MAX(p.discount_pct) d, p.price,
                                 p.regular, p.stock, pr.name, s.city
                          FROM prices p JOIN stores s ON s.store_id=p.store_id
                          LEFT JOIN products pr ON pr.plu=p.plu
                          WHERE s.network=? GROUP BY p.store_id, p.plu
                          ORDER BY d DESC LIMIT 5""", (NET,)):
        print(f"  {r['city']} {r['store_id']} {r['plu']} -{r['d']}% "
              f"{r['price']}₽ было {r['regular']}₽ ост={r['stock']} "
              f"{str(r['name'])[:30]}", flush=True)
    c.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["scan", "import", "stats", "dedupe"])
    p.add_argument("--city", default="")
    p.add_argument("--district", default="")
    p.add_argument("--lat-min", dest="lat_min", type=float, default=55.55)
    p.add_argument("--lat-max", dest="lat_max", type=float, default=56.02)
    p.add_argument("--lon-min", dest="lon_min", type=float, default=37.30)
    p.add_argument("--lon-max", dest="lon_max", type=float, default=37.95)
    p.add_argument("--step", type=float, default=0.10)
    p.add_argument("--pages", type=int, default=2)
    p.add_argument("--stores", type=int, default=3)
    p.add_argument("--min-pct", dest="min_pct", type=int, default=50)
    p.add_argument("--codes", default="")
    p.add_argument("--source", default="api")
    p.add_argument("--promo-type", dest="promo_type", default="promo")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    print("=== MAGNIT RUNNER v5.0 ===", flush=True)
    {"scan": cmd_scan, "import": cmd_import,
     "stats": cmd_stats, "dedupe": cmd_dedupe}[a.cmd](a)


if __name__ == "__main__":
    main()
