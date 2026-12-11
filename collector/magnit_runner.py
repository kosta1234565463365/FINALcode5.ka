# collector/magnit_runner.py v3.0 — Магнит: stores + prices + products (без deals)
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


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def upsert_product(c, plu, name, now, category="Магнит", img=""):
    if not plu or not name:
        return 0
    ex = c.execute("SELECT plu FROM products WHERE plu=?", (plu,)).fetchone()
    if ex:
        c.execute("UPDATE products SET name=?, last_seen_at=? WHERE plu=?", (name, now, plu))
    else:
        c.execute("""INSERT INTO products
            (plu, barcode, name, category_id, category_name, img_url, first_seen_at, last_seen_at)
            VALUES (?,?,?,?,?,?,?,?)""", (plu, "", name, "", category, img, now, now))
    return 1


def cmd_probe(a):
    c = conn()
    print(f"БД: {DB}", flush=True)
    for q, lbl in [("SELECT network n, COUNT(*) c FROM stores GROUP BY n", "СЕТИ"),
                   ("SELECT status n, COUNT(*) c FROM stores GROUP BY n", "СТАТУСЫ"),
                   ("SELECT source n, COUNT(*) c FROM prices GROUP BY n", "SOURCE")]:
        print(f"\n{lbl}:", flush=True)
        for r in c.execute(q):
            print(f"   {r['n']!r}: {r['c']}", flush=True)
    c.close()
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    codes = list(found)
    print(f"\nкодов Магнита: {len(codes)}", flush=True)
    if codes:
        res = m.catalog(codes[0], limit=50, sort="discount")
        print(f"акционных в {codes[0]}: {res['pagination'].get('totalCount')}", flush=True)
        for x in res["items"][:5]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['plu']} | {x['name'][:34]}", flush=True)


def cmd_import(a):
    c = conn()
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    print(f"найдено кодов: {len(found)}", flush=True)
    now = int(time.time())
    new = 0
    for code, s in found.items():
        if c.execute("SELECT 1 FROM stores WHERE store_id=?", (code,)).fetchone():
            print(f"  = {code} уже есть", flush=True)
            continue
        card = m.store_card(code) if a.cards else None
        if a.cards:
            time.sleep(1.3)
        src = card or s
        if a.write:
            c.execute("""INSERT INTO stores
                (store_id, sap_code, network, city, district, address, lon, lat,
                 status, created_at, last_seen_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                      (code, code, NET, a.city, a.district or "",
                       src.get("address") or "", src.get("lon"), src.get("lat"),
                       "expected", now, now))
            c.commit()
        new += 1
        print(f"  {'+' if a.write else '~'} {code} | {str(src.get('address'))[:56]}", flush=True)
    print(f"{'добавлено' if a.write else 'к добавлению'}: {new}", flush=True)
    c.close()


def cmd_scan(a):
    c = conn()
    if a.codes:
        codes = [x.strip() for x in a.codes.split(",") if x.strip()]
    else:
        codes = [r[0] for r in c.execute(
            "SELECT store_id FROM stores WHERE network=? LIMIT ?", (NET, a.stores))]
    print(f"магазинов: {len(codes)} → {codes}", flush=True)
    if not codes:
        print("⚠️ магазинов Магнита нет — сначала import --write", flush=True)
        return
    now = int(time.time())
    tot_p, tot_n, deep = 0, 0, 0
    for code in codes:
        items = m.catalog_all(code, max_pages=a.pages, only_discount=True, sort="discount")
        d = [x for x in items if (x["discount_pct"] or 0) >= a.min_pct]
        print(f"\n{code}: акционных {len(items)} | >= {a.min_pct}%: {len(d)}", flush=True)
        for x in d[:4]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['name'][:38]}", flush=True)
        deep += len(d)
        if a.write:
            rows = [(code, x["plu"], x["old_price"], x["price"], x["discount_pct"],
                     x["stock"], a.source, "card" if x["card_only"] else a.promo_type, now)
                    for x in items if x["plu"] and x["price"] is not None]
            c.executemany("""INSERT INTO prices
                (store_id, plu, regular, price, discount_pct, stock, source, promo_type, ts)
                VALUES (?,?,?,?,?,?,?,?,?)""", rows)
            for x in items:
                tot_n += upsert_product(c, x["plu"], x["name"], now)
            c.execute("UPDATE stores SET last_seen_at=?, last_ping=? WHERE store_id=?",
                      (now, now, code))
            c.commit()
            print(f"  цен: {len(rows)} | названий: {len(items)}", flush=True)
            tot_p += len(rows)
        else:
            tot_p += len(items)
        m._pause()
    print("\n" + "=" * 46, flush=True)
    print(f"цен {'записано' if a.write else 'к записи'}: {tot_p}", flush=True)
    print(f"названий обработано: {tot_n} | глубоких скидок: {deep}", flush=True)
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)
    c.close()


def cmd_stats(a):
    c = conn()
    print("МАГНИТ В БД:", flush=True)
    n = c.execute("SELECT COUNT(*) FROM stores WHERE network=?", (NET,)).fetchone()[0]
    print(f"  магазинов: {n}", flush=True)
    n = c.execute("""SELECT COUNT(*) FROM prices p JOIN stores s ON s.store_id=p.store_id
                     WHERE s.network=?""", (NET,)).fetchone()[0]
    print(f"  цен: {n}", flush=True)
    n = c.execute("SELECT COUNT(*) FROM products WHERE category_name='Магнит'").fetchone()[0]
    print(f"  названий: {n}", flush=True)
    print("\nТОП-5 СКИДОК МАГНИТА В БД:", flush=True)
    for r in c.execute("""SELECT p.store_id, p.plu, p.price, p.regular, p.discount_pct,
                                 p.stock, pr.name
                          FROM prices p JOIN stores s ON s.store_id=p.store_id
                          LEFT JOIN products pr ON pr.plu=p.plu
                          WHERE s.network=? ORDER BY p.discount_pct DESC LIMIT 5""", (NET,)):
        print(f"  {r['store_id']} {r['plu']} -{r['discount_pct']}% "
              f"{r['price']}₽ было {r['regular']}₽ ост={r['stock']} "
              f"{str(r['name'])[:34]}", flush=True)
    c.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["probe", "import", "scan", "stats"])
    p.add_argument("--lat", type=float, default=45.0355)
    p.add_argument("--lon", type=float, default=38.9753)
    p.add_argument("--city", default="Краснодар")
    p.add_argument("--district", default="")
    p.add_argument("--step", type=float, default=0.03)
    p.add_argument("--points", type=int, default=4)
    p.add_argument("--cards", action="store_true")
    p.add_argument("--pages", type=int, default=2)
    p.add_argument("--stores", type=int, default=3)
    p.add_argument("--min-pct", dest="min_pct", type=int, default=50)
    p.add_argument("--codes", default="")
    p.add_argument("--source", default="api")
    p.add_argument("--promo-type", dest="promo_type", default="promo")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    print("=== MAGNIT RUNNER v3.0 ===", flush=True)
    {"probe": cmd_probe, "import": cmd_import,
     "scan": cmd_scan, "stats": cmd_stats}[a.cmd](a)


if __name__ == "__main__":
    main()
