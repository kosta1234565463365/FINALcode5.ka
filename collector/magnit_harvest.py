# collector/magnit_harvest.py v1.2 — своё тело запроса, реальное отключение типов, сверка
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
PAGE_CAP = 3000
DETAIL = "/v1/stores-facade/search/detail"
PLAIN = "/v1/stores-facade/search"

STATS = {"req": 0, "cells": 0, "split": 0, "empty": 0, "limit": 0}
OWNERS = {}
TYPES_SEEN = {}


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def body_box(lat_min, lat_max, lon_min, lon_max, types, offset=None):
    f = {"geo": {"typeName": "box",
                 "leftTopPoint": {"latitude": lat_max, "longitude": lon_min},
                 "rightBottomPoint": {"latitude": lat_min, "longitude": lon_max}}}
    if types:
        f["storeTypeListV2"] = types
    b = {"filters": f}
    if offset is not None:
        b["pagination"] = {"offset": offset, "size": 50}
        b["sorting"] = SORT
    return b


def call(path, body):
    STATS["req"] += 1
    st, js = m._request("POST", path, body=body, base=m.WEBGATE,
                        extra_headers=m._bff_headers())
    m._pause()
    if st != 200 or not isinstance(js, dict):
        return [], 0
    data = js.get("data")
    if isinstance(data, list) and data:
        return [d for d in data if isinstance(d, dict)], js.get("totalCount") or len(data)
    items = js.get("items") or []
    if isinstance(items, dict):
        items = items.get("items") or []
    items = [d for d in items if isinstance(d, dict)]
    return items, js.get("totalCount") or len(items)


def add_real(rows, found):
    n = 0
    for r in rows:
        ex = r.get("externalId") or {}
        own = ex.get("owner") or "?"
        OWNERS[own] = OWNERS.get(own, 0) + 1
        if own != m.OWNER:
            continue
        t = r.get("storeTypeV2") or "?"
        TYPES_SEEN[t] = TYPES_SEEN.get(t, 0) + 1
        code = ex.get("storeCode")
        if code and code not in found:
            found[code] = r
            n += 1
    return n


def is_cluster(rows):
    return any(not r.get("externalId") for r in rows)


def walk(lat_min, lat_max, lon_min, lon_max, found, depth, max_depth, min_cell, types, t0):
    STATS["cells"] += 1
    rows, total = call(DETAIL, body_box(lat_min, lat_max, lon_min, lon_max, types, 0))
    h = lat_max - lat_min
    if not rows:
        STATS["empty"] += 1
        return
    need_split = is_cluster(rows) or (total or 0) > PAGE_CAP
    if need_split and depth < max_depth and h > min_cell:
        STATS["split"] += 1
        ml = (lat_min + lat_max) / 2
        mo = (lon_min + lon_max) / 2
        for a, b, c_, d in [(lat_min, ml, lon_min, mo), (lat_min, ml, mo, lon_max),
                            (ml, lat_max, lon_min, mo), (ml, lat_max, mo, lon_max)]:
            walk(a, b, c_, d, found, depth + 1, max_depth, min_cell, types, t0)
        return
    if need_split:
        STATS["limit"] += 1
        print(f"  ⚠️ предел depth={depth} total={total}", flush=True)
    new = add_real(rows, found)
    off = 50
    while total and off < total and off < PAGE_CAP:
        rows2, _ = call(DETAIL, body_box(lat_min, lat_max, lon_min, lon_max, types, off))
        if not rows2:
            break
        new += add_real(rows2, found)
        off += 50
    if new > 20 or STATS["cells"] % 10 == 0:
        print(f"  [{STATS['cells']}] {lat_min:.2f},{lon_min:.2f} total={total} "
              f"+{new} всего={len(found)} {int(time.time()-t0)}с", flush=True)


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


def probe():
    print("\n── СВЕРКА: 4 варианта на одном квадрате ──", flush=True)
    box = (55.80, 55.94, 37.45, 37.72)
    for label, path, off, types in [
        ("plain + типы", PLAIN, None, m.TYPES_V2),
        ("plain БЕЗ типов", PLAIN, None, None),
        ("detail + типы", DETAIL, 0, m.TYPES_V2),
        ("detail БЕЗ типов", DETAIL, 0, None),
    ]:
        rows, total = call(path, body_box(*box, types, off))
        real = [r for r in rows if r.get("externalId")]
        cl = len(rows) - len(real)
        own = {}
        for r in real:
            o = (r.get("externalId") or {}).get("owner") or "?"
            own[o] = own.get(o, 0) + 1
        print(f"  {label:<20} строк={len(rows):<4} кластеров={cl:<3} total={total} владельцы={own}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lat-min", dest="lat_min", type=float, default=54.75)
    p.add_argument("--lat-max", dest="lat_max", type=float, default=57.00)
    p.add_argument("--lon-min", dest="lon_min", type=float, default=35.20)
    p.add_argument("--lon-max", dest="lon_max", type=float, default=40.25)
    p.add_argument("--cell", type=float, default=0.40)
    p.add_argument("--min-cell", dest="min_cell", type=float, default=0.02)
    p.add_argument("--max-depth", dest="max_depth", type=int, default=7)
    p.add_argument("--types", default="all")
    p.add_argument("--probe-only", dest="probe_only", action="store_true")
    p.add_argument("--out", default="/tmp/msk_region_magnit.json")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    types = None if a.types == "all" else [x.strip() for x in a.types.split(",") if x.strip()]

    print("=== HARVEST РЕГИОНА v1.2 ===", flush=True)
    probe()
    if a.probe_only:
        return

    print(f"\nквадрат {a.lat_min}–{a.lat_max} / {a.lon_min}–{a.lon_max} "
          f"клетка={a.cell} типы={'ВСЕ (без фильтра)' if types is None else types}", flush=True)
    found = {}
    t0 = time.time()
    step_lon = a.cell * 1.6
    la = a.lat_min
    while la < a.lat_max - 1e-9:
        lo = a.lon_min
        top = min(la + a.cell, a.lat_max)
        while lo < a.lon_max - 1e-9:
            right = min(lo + step_lon, a.lon_max)
            walk(la, top, lo, right, found, 0, a.max_depth, a.min_cell, types, t0)
            lo += step_lon
        la += a.cell
        print(f"── ряд {la:.2f}: всего {len(found)} | запросов {STATS['req']} "
              f"| {int(time.time()-t0)}с", flush=True)

    print(f"\nИТОГО: уникальных={len(found)} запросов={STATS['req']} "
          f"клеток={STATS['cells']} дроблений={STATS['split']} пустых={STATS['empty']} "
          f"пределов={STATS['limit']} время={int(time.time()-t0)}с", flush=True)
    print("владельцы:", OWNERS, flush=True)
    print("типы Магнита:", TYPES_SEEN, flush=True)
    json.dump(found, open(a.out, "w"), ensure_ascii=False)

    cities, districts = {}, {}
    rows = []
    for code, raw in found.items():
        city, district = classify(raw)
        s = m.normalize_store(code, raw)
        cities[city] = cities.get(city, 0) + 1
        if district:
            districts[district] = districts.get(district, 0) + 1
        rows.append((code, city, district, s))
    print("по городам:", cities, flush=True)
    print("топ районов:", sorted(districts.items(), key=lambda x: -x[1])[:12], flush=True)

    c = conn()
    now = int(time.time())
    new = upd = 0
    for code, city, district, s in rows:
        if c.execute("SELECT 1 FROM stores WHERE store_id=?", (code,)).fetchone():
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
    print(f"\n{'добавлено' if a.write else 'к добавлению'}: {new} | обновлено: {upd}", flush=True)
    for r in c.execute("SELECT city, COUNT(*) n FROM stores WHERE network=? GROUP BY city ORDER BY n DESC", (NET,)):
        print(f"  в БД {r['city']}: {r['n']}", flush=True)
    print("X5:", c.execute("SELECT COUNT(*) FROM stores WHERE network='pyaterochka'").fetchone()[0], flush=True)
    c.close()
    print("режим: ЗАПИСЬ" if a.write else "режим: DRY-RUN", flush=True)


if __name__ == "__main__":
    main()
