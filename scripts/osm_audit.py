# scripts/osm_audit.py — полная проверка OSM-точек Пятёрочки через Nominatim:
# дозаполняет адреса (вместо «точка карты ...») и скрывает точки, где магазин закрылся
# (на его месте другой бизнес в пределах 40 м). Темп ≤1 запрос/с — политика Nominatim.
# Прогресс сохраняется в settings.osm_audit_idx, повторный запуск продолжает с места остановки.
import argparse
import json
import math
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db

DB = "/opt/5ka_bot/5ka_data.db"
UA = {"User-Agent": "5ka-discount-bot/1.0 (personal project; OSM data audit)"}
PYAT = ("пятёрочка", "пятерочка", "pyaterochka")


def hav(lon1, lat1, lon2, lat2):
    R = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def reverse(lat, lon):
    u = "https://nominatim.openstreetmap.org/reverse?" + urllib.parse.urlencode(
        {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 18})
    req = urllib.request.Request(u, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="обработать только N точек (тест)")
    a = ap.parse_args()

    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=60000")
    rows = c.execute("""SELECT store_id, lat, lon, address FROM stores
        WHERE store_id LIKE 'OSM%' AND status IN ('active','expected','alarm')
        ORDER BY store_id""").fetchall()
    start = int(db.sget("osm_audit_idx", "0") or 0)
    end = len(rows) if not a.limit else min(len(rows), start + a.limit)
    print(f"точек: {len(rows)} | старт с {start} | до {end}", flush=True)

    enriched = hidden = flagged = errors = 0
    for i in range(start, end):
        r = rows[i]
        try:
            d = reverse(r["lat"], r["lon"])
        except Exception as e:
            errors += 1
            print(f"ERR {r['store_id']}: {str(e)[:80]}", flush=True)
            db.sset("osm_audit_idx", str(i + 1))
            time.sleep(2)
            continue
        name = (d.get("name") or "")
        disp = d.get("display_name", "")
        head = disp.split(",")[0]
        addr = d.get("address") or {}
        if any(w in (name + " " + head).lower() for w in PYAT):
            road = addr.get("road") or addr.get("pedestrian") or addr.get("footway") or ""
            house = addr.get("house_number") or ""
            if road and ("точка карты" in (r["address"] or "") or not r["address"]):
                new = road + (", " + house if house else "")
                c.execute("UPDATE stores SET address=? WHERE store_id=?", (new, r["store_id"]))
                enriched += 1
        else:
            dist = hav(r["lon"], r["lat"], float(d.get("lon") or 0), float(d.get("lat") or 0))
            cat = d.get("category") or ""
            typ = d.get("type") or ""
            state = addr.get("state") or ""
            # скрываем только: точку вне Москвы/МО, или именной другой бизнес на том же месте.
            # безымянные объекты (терминалы, банкоматы и т.п.) — не повод скрывать магазин
            if state and state not in ("Москва", "Московская область"):
                c.execute("UPDATE stores SET status='deleted' WHERE store_id=?", (r["store_id"],))
                hidden += 1
                print(f"HIDE {r['store_id']}: вне зоны ({state})", flush=True)
            elif name and dist < 40 and (cat == "shop" or typ in ("restaurant", "cafe", "fast_food", "pharmacy")):
                c.execute("UPDATE stores SET status='deleted' WHERE store_id=?", (r["store_id"],))
                hidden += 1
                print(f"HIDE {r['store_id']}: {name} ({dist:.0f} м)", flush=True)
            else:
                flagged += 1
                print(f"FLAG {r['store_id']}: {head or disp[:60]} ({dist:.0f} м, {cat}/{typ})", flush=True)
        c.commit()
        db.sset("osm_audit_idx", str(i + 1))
        if (i + 1) % 50 == 0:
            print(f"прогресс {i+1}/{end} | адресов: {enriched} | скрыто: {hidden} | спорных: {flagged} | ошибок: {errors}", flush=True)
        time.sleep(1.1)
    c.close()
    print(f"ИТОГ: адресов заполнено {enriched} | скрыто {hidden} | спорных {flagged} | ошибок {errors}", flush=True)


if __name__ == "__main__":
    main()