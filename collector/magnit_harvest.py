# collector/magnit_harvest.py v1.0 — адаптивный сбор региона (квадродерево) + импорт
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"
MOS_FIAS = "0c5b2444-70a0-4932-980c-b4dc0d3f02b5"
SORT = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}

STATS = {"req": 0, "cells": 0, "split": 0, "empty": 0, "cluster_limit": 0}


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def fetch(lat_min, lat_max, lon_min, lon_max, offset=0):
    STATS["req"] += 1
    rows, total = m.stores_in_box(lat_max, lon_min, lat_min, lon_max,
                                  pagination={"offset": offset, "size": 50},
                                  sorting=SORT)
    m._pause()
    return rows, total


def is_cluster(rows):
    return any(isinstance(r, dict) and not r.get("externalId") for r in rows)


def add_real(rows, found):
    n = 0
    for r in rows:
        ex = r.get("externalId") or {}
        if ex.get("owner") != m.OWNER:
            continue
        code = ex.get("storeCode")
        if code and code not in found:
            found[code] = r
            n += 1
    return n


def collect(lat_min, lat_max, lon_min, lon_max, found, total):
    off = 50
    while total and off < total and off < 1500:
        rows, _ = fetch(lat_min, lat_max, lon_min, lon_max, offset=off)
        if not rows:
            break
        add_real(rows, found)
        off += 50


def walk(lat_min, lat_max, lon_min, lon_max, found, depth, max_depth, min_cell, t0):
    STATS["cells"] += 1
    rows, total = fetch(lat_min, lat_max, lon_min, lon_max)
    h = lat_max - lat_min
    if not rows:
        STATS["empty"] += 1
        return
    if is_cluster(rows):
        if depth >= max_depth or h <= min_cell:
            STATS["cluster_limit"] += 1
            print(f"  ⚠️ кластеры на пределе depth={depth} {lat_min:.3f},{lon_min:.3f}", flush=True)
            return
        STATS["split"] += 1
        ml = (lat_min + lat_max) / 2
        mo = (lon_min + lon_max) / 2
        for a, b, c_, d in [(lat_min, ml, lon_min, mo), (lat_min, ml, mo, lon_max),
                            (ml, lat_max, lon_min, mo), (ml, lat_max, mo, lon_max)]:
            walk(a, b, c_, d, found, depth + 1, max_depth, min_cell, t0)
        return
    new = add_real(rows, found)
    collect(lat_min, lat_max, lon_min, lon_max, found, total)
    if STATS["cells"] % 10 == 0 or new > 20:
        print(f"  [{STATS['cells']}] {lat_min:.2f},{lon_min:.2f} total={total} "
              f"+{new} всего={len(found)} дроблений={STATS['split']} "
              f"{int(time.time()-t0)}с", flush=True)


def classify(raw):
    addr = raw.get("address") or ""
    fias = raw.get("cityFiasId") or ""
    if "Московская обл" in addr or "Московская область" in addr:
        g = re.search(r"\bг\.?\s+([А-ЯЁ][а-яёА-ЯЁ\-]+)", addr)
        if g:
            return "Московская обл", g.group(1)
        r = re.search(r"([А-ЯЁ][а-яё\-]+)\s+р-н", addr)
        return "Московская обл", (r.group(1) if r else "")
    if fias == MOS_FIAS or re.search(r"\bМосква\b", addr):
        return "Москва", ""
    return "Московская обл", ""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lat-min", dest="lat_min", type=float, default=54.75)
    p.add_argument("--lat-max", dest="lat_max", type=float, default=57.00)
    p.add_argument("--lon-min", dest="lon_min", type=float, default=35.20)
    p.add_argument("--lon-max", dest="lon_max", type=float, default=40.25)
    p.add_argument("--cell", type=float, default=0.40)
    p.add_argument("--min-cell", dest="min_cell", type=float, default=0.02)
    p.add_argument("--max-depth", dest="max_depth", type=int, default=6)
    p.add_argument("--out", default="/tmp/msk_region_magnit.json")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()

    print("=== HARVEST РЕГИОНА v1.0 ===", flush=True)
    print(f"квадрат {a.lat_min}–{a.lat_max} / {a.lon_min}–{a.lon_max} "
          f"клетка={a.cell} мин={a.min_cell} глубина={a.max_depth}", flush=True)

    found = {}
    t0 = time.time()
    step_lon = a.cell * 1.6
    la = a.lat_min
    while la < a.lat_max - 1e-9:
        lo = a.lon_min
        top = min(la + a.cell, a.lat_max)
        while lo < a.lon_max - 1e-9:
            right = min(lo + step_lon, a.lon_max)
            walk(la, top, lo, right, found, 0, a.max_depth, a.min_cell, t0)
            lo += step_lon
        la += a.cell
        print(f"── ряд {la:.2f}: всего {len(found)} | запросов {STATS['req']} "
              f"| {int(time.time()-t0)}с", flush=True)

    print(f"\nИТОГО: уникальных={len(found)} запросов={STATS['req']} "
          f"клеток={STATS['cells']} дроблений={STATS['split']} пустых={STATS['empty']} "
          f"пределов={STATS['cluster_limit']} время={int(time.time()-t0)}с", flush=True)

    json.dump(found, open(a.out, "w"), ensure_ascii=False)
    print(f"сохранено: {a.out}", flush=True)

    cities, types, districts = {}, {}, {}
    rows = []
    for code, raw in found.items():
        city, district = classify(raw)
        s = m.normalize_store(code, raw)
        cities[city] = cities.get(city, 0) + 1
        types[s["store_type"]] = types.get(s["store_type"], 0) + 1
        if district:
            districts[district] = districts.get(district, 0) + 1
        rows.append((code, city, district, s))
    print("по городам:", cities, flush=True)
    print("по типам:", types, flush=True)
    top = sorted(districts.items(), key=lambda x: -x[1])[:12]
    print("топ районов области:", top, flush=True)

    c = conn()
    now = int(time.time())
    new = upd = 0
    for code, city, district, s in rows:
        ex = c.execute("SELECT store_id FROM stores WHERE store_id=?", (code,)).fetchone()
        if ex:
            if a.write:
                c.execute("""UPDATE stores SET store_type=?, city=?, district=?,
                             address=COALESCE(NULLIF(address,''),?) WHERE store_id=?""",
                          (s["store_type"], city, district, s["address"], code))
            upd += 1
            continue
        if a.write:
            c.execute("""INSERT INTO stores
                (store_id, sap_code, network, city, district, address, lon, lat,
                 status, created_at, last_seen_at, store_type)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (code, code, NET, city, district, s["address"], s["lon"], s["lat"],
                       "expected", now, now, s["store_type"]))
        new += 1
    if a.write:
        c.commit()
    print(f"\n{'добавлено' if a.write else 'к добавлению'}: {new} | "
          f"{'обновлено' if a.write else 'к обновлению'}: {upd}", flush=True)
    for r in c.execute("SELECT city, COUNT(*) n FROM stores WHERE network=? GROUP BY city ORDER BY n DESC", (NET,)):
        print(f"  в БД {r['city']}: {r['n']}", flush=True)
    print("X5:", c.execute("SELECT COUNT(*) FROM stores WHERE network='pyaterochka'").fetchone()[0], flush=True)
    c.close()
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)


if __name__ == "__main__":
    main()
