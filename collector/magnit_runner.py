# collector/magnit_runner.py v2.0 — коллектор Магнита под реальную схему (network/regular)
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB_PATH = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"

STORE_MAP = {
    "store_id": ["store_id"],
    "sap_code": ["sap_code"],
    "chain": ["network", "chain"],
    "city": ["city"],
    "district": ["district"],
    "address": ["address"],
    "status": ["status"],
    "lat": ["lat"],
    "lon": ["lon"],
    "created_at": ["created_at"],
    "last_seen_at": ["last_seen_at"],
}
PRICE_MAP = {
    "store_id": ["store_id"],
    "plu": ["plu"],
    "price": ["price"],
    "old_price": ["regular", "old_price"],
    "discount_pct": ["discount_pct"],
    "stock": ["stock"],
    "ts": ["ts"],
    "source": ["source"],
    "promo_type": ["promo_type"],
    "chain": ["network", "chain"],
}
REQUIRED_PRICE = ("store_id", "plu", "price", "ts")


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def cols(c, t):
    return [r[1] for r in c.execute(f"PRAGMA table_info({t})")]


def build_map(c, t, spec):
    have = cols(c, t)
    mp, miss = {}, []
    for f, cand in spec.items():
        hit = next((x for x in cand if x in have), None)
        if hit:
            mp[f] = hit
        else:
            miss.append(f)
    return mp, miss, have


def tables(c):
    return [r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def cmd_probe(a):
    c = conn()
    print(f"БД: {DB_PATH}", flush=True)
    print("ТАБЛИЦЫ:", tables(c), flush=True)

    sm, _, have_s = build_map(c, "stores", STORE_MAP)
    pm, _, have_p = build_map(c, "prices", PRICE_MAP)
    print("\nstores колонки:", have_s, flush=True)
    print("stores мэппинг:", sm, flush=True)
    print("\nprices колонки:", have_p, flush=True)
    print("prices мэппинг:", pm, flush=True)
    lack = [k for k in REQUIRED_PRICE if k not in pm]
    print("\nне хватает для записи:", lack or "нет — запись возможна", flush=True)

    if "chain" in sm:
        print("\nСЕТИ в stores:", flush=True)
        for r in c.execute(f"SELECT {sm['chain']} AS n, COUNT(*) c FROM stores GROUP BY n"):
            print(f"   {r['n']!r}: {r['c']}", flush=True)
    if "source" in pm:
        print("\nSOURCE в prices:", flush=True)
        for r in c.execute(f"SELECT {pm['source']} AS n, COUNT(*) c FROM prices GROUP BY n"):
            print(f"   {r['n']!r}: {r['c']}", flush=True)
    if "promo_type" in pm:
        print("\nPROMO_TYPE в prices:", flush=True)
        for r in c.execute(f"SELECT {pm['promo_type']} AS n, COUNT(*) c FROM prices GROUP BY n"):
            print(f"   {r['n']!r}: {r['c']}", flush=True)

    print("\nПРИМЕР stores:", flush=True)
    r = c.execute("SELECT * FROM stores LIMIT 1").fetchone()
    if r:
        print("  ", dict(r), flush=True)
    print("\nПРИМЕР prices:", flush=True)
    r = c.execute("SELECT * FROM prices ORDER BY ts DESC LIMIT 1").fetchone()
    if r:
        print("  ", dict(r), flush=True)

    for t in tables(c):
        cl = cols(c, t)
        if any(x in cl for x in ("name", "title")) and "plu" in cl:
            n = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"\nТАБЛИЦА НАЗВАНИЙ: {t} ({n}) → {cl}", flush=True)
    c.close()

    print("\n── ПРОБА МАГНИТА ──", flush=True)
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    codes = list(found)
    print(f"кодов: {len(codes)} → {codes[:8]}", flush=True)
    if codes:
        res = m.catalog(codes[0], limit=50, sort="discount")
        print(f"акционных в {codes[0]}: {res['pagination'].get('totalCount')}", flush=True)
        for x in res["items"][:5]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['plu']} | карта={x['card_only']} | {x['name'][:34]}", flush=True)


def cmd_import(a):
    c = conn()
    sm, _, _ = build_map(c, "stores", STORE_MAP)
    if "store_id" not in sm:
        print("❌ нет store_id", flush=True)
        return
    found = m.grid_codes(a.lat, a.lon, step=a.step, max_points=a.points)
    print(f"найдено кодов: {len(found)}", flush=True)
    now = int(time.time())
    new = 0
    for code, s in found.items():
        ex = c.execute("SELECT 1 FROM stores WHERE store_id=?", (code,)).fetchone()
        if ex:
            print(f"  = {code} уже есть", flush=True)
            continue
        card = m.store_card(code) if a.cards else None
        if a.cards:
            time.sleep(1.3)
        src = card or s
        row = {"store_id": code, "sap_code": code, "chain": NET,
               "city": a.city, "district": a.district or None,
               "address": src.get("address") or "",
               "status": "expected",
               "lat": src.get("lat"), "lon": src.get("lon"),
               "created_at": now, "last_seen_at": now}
        f = {sm[k]: v for k, v in row.items() if k in sm}
        if a.write:
            c.execute(f"INSERT INTO stores ({','.join(f)}) VALUES ({','.join('?'*len(f))})",
                      tuple(f.values()))
            c.commit()
        new += 1
        print(f"  {'+' if a.write else '~'} {code} | {str(row['address'])[:56]}", flush=True)
    print(f"{'добавлено' if a.write else 'к добавлению'}: {new}", flush=True)
    c.close()


def cmd_scan(a):
    c = conn()
    sm, _, _ = build_map(c, "stores", STORE_MAP)
    pm, _, _ = build_map(c, "prices", PRICE_MAP)
    lack = [k for k in REQUIRED_PRICE if k not in pm]
    if lack:
        print(f"❌ не хватает колонок: {lack}", flush=True)
        return
    if a.codes:
        codes = [x.strip() for x in a.codes.split(",") if x.strip()]
    else:
        q = "SELECT store_id FROM stores"
        if "chain" in sm:
            q += f" WHERE {sm['chain']}=?"
            rows = c.execute(q + f" LIMIT {int(a.stores)}", (NET,)).fetchall()
        else:
            rows = c.execute(q + f" LIMIT {int(a.stores)}").fetchall()
        codes = [r[0] for r in rows]
    print(f"магазинов: {len(codes)} → {codes[:8]}", flush=True)
    total, deep = 0, 0
    now = int(time.time())
    for code in codes:
        items = m.catalog_all(code, max_pages=a.pages, only_discount=True, sort="discount")
        d = [x for x in items if (x["discount_pct"] or 0) >= a.min_pct]
        print(f"\n{code}: акционных {len(items)} | >= {a.min_pct}%: {len(d)}", flush=True)
        for x in d[:4]:
            print(f"  -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
                  f"ост={x['stock']} | {x['name'][:38]}", flush=True)
        deep += len(d)
        ins = 0
        if a.write:
            for x in items:
                row = {"store_id": code, "plu": x["plu"], "price": x["price"],
                       "old_price": x["old_price"], "discount_pct": x["discount_pct"],
                       "stock": x["stock"], "ts": now, "chain": NET,
                       "source": a.source,
                       "promo_type": "card" if x["card_only"] else a.promo_type}
                f = {pm[k]: v for k, v in row.items() if k in pm}
                c.execute(f"INSERT INTO prices ({','.join(f)}) VALUES ({','.join('?'*len(f))})",
                          tuple(f.values()))
                ins += 1
            c.commit()
            print(f"  записано: {ins}", flush=True)
            total += ins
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
    {"probe": cmd_probe, "import": cmd_import, "scan": cmd_scan}[a.cmd](a)


if __name__ == "__main__":
    main()
