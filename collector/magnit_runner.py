# collector/magnit_runner.py v2.0 — коллектор Магнита (реальная схема: network / regular)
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


def cmd_probe(a):
    c = conn()
    print(f"БД: {DB}", flush=True)
    print("\nСЕТИ в stores:", flush=True)
    for r in c.execute("SELECT network n, COUNT(*) c FROM stores GROUP BY n ORDER BY c DESC"):
        print(f"   {r['n']!r}: {r['c']}", flush=True)
    print("\nSOURCE в prices:", flush=True)
    for r in c.execute("SELECT source n, COUNT(*) c FROM prices GROUP BY n ORDER BY c DESC"):
        print(f"   {r['n']!r}: {r['c']}", flush=True)
    print("\nPROMO_TYPE в prices:", flush=True)
    for r in c.execute("SELECT promo_type n, COUNT(*) c FROM prices GROUP BY n ORDER BY c DESC"):
        print(f"   {r['n']!r}: {r['c']}", flush=True)
    print("\nSTATUS в stores:", flush=True)
    for r in c.execute("SELECT status n, COUNT(*) c FROM stores GROUP BY n ORDER BY c DESC"):
        print(f"   {r['n']!r}: {r['c']}", flush=True)
    r = c.execute("SELECT * FROM stores LIMIT 1").fetchone()
    print("\nПРИМЕР stores:", dict(r) if r else None, flush=True)
    r = c.execute("SELECT * FROM prices ORDER BY ts DESC LIMIT 1").fetchone()
    print("ПРИМЕР prices:", dict(r) if r else None, flush=True)
    print("\nТАБЛИЦЫ:", [x[0] for x in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")], flush=True)
    c.close()
    print("\n── МАГНИТ ──", flush=True)
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    codes = list(found)
    print(f"кодов: {len(codes)}", flush=True)
    if codes:
        res = m.catalog(codes[0], limit=50, sort="discount")
        print(f"акционных в {codes[0]}: {res['pagination'].get('totalCount')}", flush=True)
        for x in res["items"][:5]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['plu']} | карта={x['card_only']}", flush=True)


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
        vals = (code, code, NET, a.city, a.district or None,
                src.get("address") or "", src.get("lon"), src.get("lat"),
                "expected", now, now)
        if a.write:
            c.execute("""INSERT INTO stores
                (store_id, sap_code, network, city, district, address, lon, lat,
                 status, created_at, last_seen_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", vals)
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
        print("⚠️ магазинов Магнита в БД нет — сначала import --write", flush=True)
        return
    now = int(time.time())
    total, deep = 0, 0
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
            c.commit()
            print(f"  записано: {len(rows)}", flush=True)
            total += len(rows)
        else:
            total += len(items)
        m._pause()
    print("\n" + "=" * 46, flush=True)
    print(f"{'записано' if a.write else 'к записи'}: {total} | глубоких: {deep}", flush=True)
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)
    c.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["probe", "import", "scan"])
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
    print("=== MAGNIT RUNNER v2.0 ===", flush=True)
    {"probe": cmd_probe, "import": cmd_import, "scan": cmd_scan}[a.cmd](a)


if __name__ == "__main__":
    main()
