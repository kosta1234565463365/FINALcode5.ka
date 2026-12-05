# scripts/import_stores.py v3.1 — без предварительных проб: тихий старт + ретраи как в рабочем scan_store
import sys
import json
import time
import random
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager
from collector.fetcher import Fetcher
from utils import geo

LON_MIN, LON_MAX, LON_STEP = 35.90, 39.80, 0.07
LAT_MIN, LAT_MAX, LAT_STEP = 54.40, 56.90, 0.045
PAUSE = (1.5, 2.5)
RESTART_EVERY = 400
QUIET_START = 20
ABORT_EMPTY = 12


def _variants(lon, lat):
    return [
        f"https://5d.5ka.ru/api/orders/v1/orders/stores/?lon={lon}&lat={lat}",
        f"https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude={lon}&latitude={lat}",
        f"https://5d.5ka.ru/api/orders/v3/orders/stores/?lon={lon}&lat={lat}",
    ]


def _grid():
    pts = []
    lat = LAT_MIN
    while lat <= LAT_MAX + 1e-9:
        lon = LON_MIN
        while lon <= LON_MAX + 1e-9:
            pts.append((round(lon, 4), round(lat, 4)))
            lon += LON_STEP
        lat += LAT_STEP
    return pts


def _total():
    c = db.get_conn()
    n = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id NOT LIKE 'L%'").fetchone()["c"]
    c.close()
    return n


def _save(rows):
    added = 0
    c = db.get_conn()
    for s in rows:
        sid = str(s.get("sap_code") or s.get("id") or s.get("store_id") or "").strip()
        if not sid or sid.startswith("L"):
            continue
        try:
            lon = float(s.get("lon") or s.get("longitude") or 0)
            lat = float(s.get("lat") or s.get("latitude") or 0)
        except Exception:
            continue
        if not lon or not lat:
            continue
        addr = str(s.get("shop_address") or s.get("address") or "").strip() or sid
        city = str(s.get("store_city") or s.get("city") or "").strip()
        if not city:
            city = "Москва" if geo.haversine(lon, lat, 37.62, 55.75) < 0.35 else "Московская область"
        known = db.get_store(sid)
        db.upsert_store(sid, sid, city, addr, lon, lat)
        if city == "Москва":
            c.execute("UPDATE stores SET district=? WHERE store_id=? AND (district='' OR district IS NULL)",
                      (geo.district(lat, lon), sid))
            c.commit()
        if not known:
            added += 1
    c.close()
    return added


def main():
    db.init_schema()
    pts = _grid()
    start = int(db.sget("import_idx", "0") or 0)
    print("=== ИМПОРТ: Москва + Московская область (v3.1) ===", flush=True)
    print(f"Точек сетки: {len(pts)} | старт с {start} | в базе сейчас: {_total()}", flush=True)

    bm = BrowserManager()
    f = Fetcher(bm)
    new, seen, fail = 0, set(), 0
    try:
        bm.start()
        print(f"⏳ Тишина {QUIET_START} сек перед первым запросом…", flush=True)
        time.sleep(QUIET_START)
        t0 = time.time()
        for i in range(start, len(pts)):
            lon, lat = pts[i]
            rows = []
            for u in _variants(lon, lat):
                r = f._api(u, retries=2)
                if not r:
                    continue
                try:
                    data = json.loads(r.get("t") or "[]")
                except Exception:
                    continue
                rows = geo.as_store_list(data)
                if rows:
                    break
            if rows:
                fail = 0
                new += _save(rows)
                for s in rows:
                    seen.add(str(s.get("sap_code") or s.get("id") or ""))
            else:
                fail += 1
            db.sset("import_idx", str(i + 1))
            bm.increment_request()
            if i < 20 or (i + 1) % 25 == 0:
                el = time.time() - t0
                eta = el / max(1, i + 1 - start) * (len(pts) - i - 1)
                print(f"✅ {i+1}/{len(pts)} | новых: {new} | уникальных: {len(seen)} | "
                      f"в базе: {_total()} | ETA {eta/60:.0f} мин", flush=True)
            if (i + 1) % RESTART_EVERY == 0:
                print("♻️ Плановый перезапуск браузера (RAM)", flush=True)
                bm.restart()
                time.sleep(QUIET_START)
            if fail >= ABORT_EMPTY and not seen:
                print("❌ Первые 12 точек пустые даже с ретраями — останавливаюсь.", flush=True)
                return
            time.sleep(random.uniform(*PAUSE))
        db.sset("import_idx", "0")
        print(f"✅ ГОТОВО: добавлено {new} | уникальных {len(seen)} | всего в базе {_total()}", flush=True)
    finally:
        bm.stop()
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        print("=== импорт завершён, коллектор возвращён ===", flush=True)


if __name__ == "__main__":
    main()
