# scripts/import_stores.py v1.0 — массовый импорт магазинов Москвы через браузер (гео-сетка)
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

CITY = "Москва"
LON_MIN, LON_MAX, STEP_LON = 37.30, 37.95, 0.05
LAT_MIN, LAT_MAX, STEP_LAT = 55.53, 55.95, 0.025
PAUSE = (1.5, 2.5)


def _grid():
    pts = []
    lon = LON_MIN
    while lon <= LON_MAX + 1e-9:
        lat = LAT_MIN
        while lat <= LAT_MAX + 1e-9:
            pts.append((round(lon, 4), round(lat, 4)))
            lat += STEP_LAT
        lon += STEP_LON
    return pts


def _wait_spuid(bm, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        try:
            sp = bm.page.evaluate("localStorage.getItem('_SPUID')")
            if sp:
                db.sset("spuid", sp)
                return sp
        except Exception:
            pass
        time.sleep(2)
    return ""


def _point(f, lon, lat):
    urls = [geo.GEO_URL.format(lon=lon, lat=lat),
            "https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude=%s&latitude=%s" % (lon, lat)]
    for u in urls:
        r = f._api(u, retries=2)
        if not r:
            continue
        try:
            data = json.loads(r.get("t") or "[]")
        except Exception:
            continue
        st = geo.as_store_list(data)
        if st:
            return st
    return []


def _save(rows):
    added = 0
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
        city = str(s.get("store_city") or s.get("city") or CITY).strip() or CITY
        known = db.get_store(sid)
        db.upsert_store(sid, sid, city, addr, lon, lat)
        c = db.get_conn()
        c.execute("UPDATE stores SET district=? WHERE store_id=? AND (district='' OR district IS NULL)",
                  (geo.district(lat, lon), sid))
        c.commit()
        c.close()
        if not known:
            added += 1
    return added


def _total():
    c = db.get_conn()
    n = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id NOT LIKE 'L%'").fetchone()["c"]
    c.close()
    return n


def main():
    db.init_schema()
    pts = _grid()
    start_idx = int(db.sget("import_idx", "0") or 0)
    print(f"=== ИМПОРТ МАГАЗИНОВ {CITY} ===", flush=True)
    print(f"Точек сетки: {len(pts)} | старт с {start_idx} | в базе сейчас: {_total()}", flush=True)

    bm = BrowserManager()
    new_total = 0
    try:
        bm.ensure_ready()
        sp = _wait_spuid(bm)
        if not sp:
            print("❌ Сессия (_SPUID) не получена за 120 сек — импорт не запущен", flush=True)
            return
        print(f"✅ Сессия получена: {sp[:12]}…", flush=True)

        f = Fetcher(bm)
        empty_streak = 0
        for i in range(start_idx, len(pts)):
            lon, lat = pts[i]
            try:
                rows = _point(f, lon, lat)
            except Exception as e:
                print(f"❌ точка {i} ({lon},{lat}): {e}", flush=True)
                rows = []
            if rows:
                new_total += _save(rows)
                empty_streak = 0
            else:
                empty_streak += 1
            db.sset("import_idx", str(i + 1))
            if (i + 1) % 10 == 0 or i == start_idx:
                print(f"✅ {i+1}/{len(pts)} | новых: {new_total} | всего в базе: {_total()}", flush=True)
            if i - start_idx >= 5 and new_total == 0 and empty_streak >= 6:
                print("❌ Первые 6 точек пустые — гео не отвечает. Останавливаю, чтобы не гонять впустую.", flush=True)
                return
            time.sleep(random.uniform(*PAUSE))
        db.sset("import_idx", "0")
        print(f"✅ ГОТОВО | добавлено магазинов: {new_total} | всего в базе: {_total()}", flush=True)
    finally:
        try:
            bm.stop()
        except Exception:
            pass
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        print("✅ Коллектор возвращён в работу", flush=True)


if __name__ == "__main__":
    main()
