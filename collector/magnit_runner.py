# collector/magnit_runner.py v1.0 — коллектор Магнита (не трогает логику X5)
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB_PATH = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
CHAIN = "magnit"

PRICE_MAP = {
    "store_id": ["store_id", "store_code", "shop_code"],
    "plu": ["plu", "product_id", "sku", "goods_id"],
    "name": ["name", "title", "product_name"],
    "price": ["price", "price_current", "promo_price", "price_discount"],
    "old_price": ["old_price", "price_regular", "regular", "base_price", "price_old"],
    "discount_pct": ["discount_pct", "discount", "sale_percent", "pct", "discount_percent"],
    "stock": ["stock", "quantity", "stock_limit", "qty"],
    "category": ["category", "category_name", "cat", "cat_name"],
    "ts": ["ts", "created_at", "updated_at", "time"],
    "chain": ["chain"],
}
STORE_MAP = {
    "store_id": ["store_id", "store_code"],
    "city": ["city", "city_name"],
    "address": ["address", "addr"],
    "status": ["status"],
    "lat": ["lat", "latitude"],
    "lon": ["lon", "longitude", "lng"],
    "chain": ["chain"],
    "name": ["name", "title"],
}
REQUIRED_PRICE = ("store_id", "plu", "price", "ts")


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def cols(c, table):
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")]


def build_map(c, table, spec):
    have = cols(c, table)
    mapping, missing = {}, []
    for field, candidates in spec.items():
        hit = next((x for x in candidates if x in have), None)
        if hit:
            mapping[field] = hit
        else:
            missing.append(field)
    return mapping, missing, have


def ensure_chain(c, write=False):
    added = []
    for t in ("stores", "prices"):
        if "chain" not in cols(c, t):
            if write:
                c.execute(f"ALTER TABLE {t} ADD COLUMN chain TEXT DEFAULT '5ka'")
                c.execute(f"UPDATE {t} SET chain='5ka' WHERE chain IS NULL")
                c.commit()
                added.append(t)
            else:
                added.append(t + " (dry-run)")
    return added


def cmd_probe(a):
    c = conn()
    print(f"БД: {DB_PATH}", flush=True)
    for t in ("stores", "prices"):
        pm, miss, have = build_map(c, t, PRICE_MAP if t == "prices" else STORE_MAP)
        n = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"\n== {t} ({n} строк)", flush=True)
        print("   колонки:", have, flush=True)
        print("   мэппинг:", pm, flush=True)
        print("   нет полей:", miss, flush=True)
    pm, miss, _ = build_map(c, "prices", PRICE_MAP)
    lack = [k for k in REQUIRED_PRICE if k not in pm]
    print("\nобязательные для записи:", REQUIRED_PRICE, flush=True)
    print("не хватает:", lack or "нет — запись возможна", flush=True)
    print("chain добавить в:", ensure_chain(c, write=False) or "уже есть", flush=True)
    c.close()

    print("\n── ПРОБА МАГНИТА ──", flush=True)
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    codes = list(found)
    print(f"кодов: {len(codes)} → {codes[:8]}", flush=True)
    if not codes:
        return
    res = m.catalog(codes[0], limit=50, sort="discount")
    print(f"акционных в {codes[0]}: {res['pagination'].get('totalCount')}", flush=True)
    for x in res["items"][:5]:
        print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
              f"ост={x['stock']} | {x['plu']} | {x['name'][:36]}", flush=True)


def cmd_import(a):
    c = conn()
    if a.write:
        ensure_chain(c, write=True)
    sm, miss, have = build_map(c, "stores", STORE_MAP)
    if "store_id" not in sm:
        print("❌ нет store_id в stores", flush=True)
        return
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    print(f"найдено кодов: {len(found)}", flush=True)
    new = 0
    for code, s in found.items():
        ex = c.execute(f"SELECT 1 FROM {sm['store_id']} LIMIT 1".replace(sm["store_id"], "stores")
                       + f" WHERE {sm['store_id']}=?", (code,)).fetchone()
        if ex:
            continue
        card = m.store_card(code) if a.cards else None
        time.sleep(1.3)
        row = {"store_id": code, "chain": CHAIN,
               "city": a.city, "address": (card or s).get("address") or s.get("address"),
               "status": "expected", "name": s.get("name") or "",
               "lat": (card or {}).get("lat") or s.get("lat"),
               "lon": (card or {}).get("lon") or s.get("lon")}
        fields = {sm[k]: v for k, v in row.items() if k in sm}
        if a.write:
            names = ",".join(fields)
            qs = ",".join("?" * len(fields))
            c.execute(f"INSERT INTO stores ({names}) VALUES ({qs})", tuple(fields.values()))
            c.commit()
        new += 1
        print(f"  {'+' if a.write else '~'} {code} | {str(row['address'])[:56]}", flush=True)
    print(f"{'добавлено' if a.write else 'к добавлению'}: {new}", flush=True)
    c.close()


def cmd_scan(a):
    c = conn()
    if a.write:
        ensure_chain(c, write=True)
    pm, miss, _ = build_map(c, "prices", PRICE_MAP)
    lack = [k for k in REQUIRED_PRICE if k not in pm]
    if lack:
        print(f"❌ не хватает колонок: {lack} — запись невозможна", flush=True)
        return
    sm, _, _ = build_map(c, "stores", STORE_MAP)
    q = f"SELECT {sm['store_id']} AS sid FROM stores"
    if "chain" in sm:
        q += f" WHERE {sm['chain']}=?"
        rows = c.execute(q + f" LIMIT {int(a.stores)}", (CHAIN,)).fetchall()
    else:
        rows = c.execute(q + f" LIMIT {int(a.stores)}").fetchall()
    codes = [r["sid"] for r in rows]
    if a.codes:
        codes = [x.strip() for x in a.codes.split(",") if x.strip()]
    print(f"магазинов к скану: {len(codes)} → {codes[:8]}", flush=True)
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
            now = int(time.time())
            ins = 0
            for x in items:
                row = {"store_id": code, "plu": x["plu"], "name": x["name"],
                       "price": x["price"], "old_price": x["old_price"],
                       "discount_pct": x["discount_pct"], "stock": x["stock"],
                       "category": None, "ts": now, "chain": CHAIN}
                fields = {pm[k]: v for k, v in row.items() if k in pm}
                names = ",".join(fields)
                qs = ",".join("?" * len(fields))
                c.execute(f"INSERT INTO prices ({names}) VALUES ({qs})", tuple(fields.values()))
                ins += 1
            c.commit()
            print(f"  записано строк: {ins}", flush=True)
            total += ins
        else:
            total += len(items)
        m._pause()
    print("\n" + "=" * 46, flush=True)
    print(f"{'записано' if a.write else 'к записи'}: {total} | глубоких скидок: {deep}", flush=True)
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN (ничего не изменено)", flush=True)
    c.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["probe", "import", "scan"])
    p.add_argument("--lat", type=float, default=45.0355)
    p.add_argument("--lon", type=float, default=38.9753)
    p.add_argument("--city", default="Краснодар")
    p.add_argument("--step", type=float, default=0.03)
    p.add_argument("--points", type=int, default=4)
    p.add_argument("--cards", action="store_true")
    p.add_argument("--pages", type=int, default=2)
    p.add_argument("--stores", type=int, default=3)
    p.add_argument("--min-pct", dest="min_pct", type=int, default=50)
    p.add_argument("--codes", default="")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    {"probe": cmd_probe, "import": cmd_import, "scan": cmd_scan}[a.cmd](a)


if __name__ == "__main__":
    main()
