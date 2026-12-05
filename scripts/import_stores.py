# scripts/import_stores.py v3.0 — все магазины Москвы и области
# 1) ждём созревания сессии по КАТАЛОГУ (доказанно рабочий запрос, 200)
# 2) подбираем рабочий адрес списка магазинов из 5 вариантов
# 3) долгий фоновый импорт сеткой, возобновление с места обрыва
import sys
import json
import time
import random
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager
from utils import geo

LON_MIN, LON_MAX, LON_STEP = 35.90, 39.80, 0.07
LAT_MIN, LAT_MAX, LAT_STEP = 54.40, 56.90, 0.045
PAUSE = (1.5, 2.5)
RESTART_EVERY = 400
CAT_PROBE = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"

JS = ('async (u) => { try { const r = await fetch(u, {credentials: "include"}); '
      'return {s: r.status, t: await r.text()}; } catch(e) { return {s: 0, t: String(e)}; } }')


def _variants(lon, lat):
    return [
        f"https://5d.5ka.ru/api/orders/v1/orders/stores/?lon={lon}&lat={lat}",
        f"https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude={lon}&latitude={lat}",
        f"https://5d.5ka.ru/api/orders/v3/stores/?lon={lon}&lat={lat}",
        f"https://5d.5ka.ru/api/orders/v3/orders/stores/?lon={lon}&lat={lat}",
        f"https://5d.5ka.ru/api/catalog/v2/stores/?lon={lon}&lat={lat}",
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


def _fetch(bm, url):
    try:
        r = bm.page.evaluate(JS, url)
        return r if r else None
    except Exception:
        return None


def _total():
    c = db.get_conn()
    n = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id NOT LIKE 'L%'").fetchone()["c"]
    c.close()
    return n


def _wait_session(bm, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = _fetch(bm, CAT_PROBE)
        if r and r.get("s") == 200:
            print(f"✅ Сессия дозрела за {int(time.time() - t0)} сек (каталог 200)", flush=True)
            return True
        time.sleep(5)
    print("❌ Сессия не дозрела за 180 сек", flush=True)
    return False


def _pick_variant(bm):
    points = ((37.62, 55.75), (37.6481, 55.8543), (37.70, 55.80))
    for pi, (lon, lat) in enumerate(points):
        for vi, u in enumerate(_variants(lon, lat)):
            r = _fetch(bm, u)
            if not r:
                continue
            if r.get("s") != 200:
                if pi == 0:
                    print(f"❌ {r.get('s')} {u[21:85]}", flush=True)
                continue
            try:
                data = json.loads(r.get("t") or "[]")
            except Exception:
                continue
            st = geo.as_store_list(data)
            if st:
                print(f"✅ РАБОЧИЙ АДРЕС списка: вариант {vi} | магазинов в ответе: {len(st)}", flush=True)
                return vi
    return None


def _stores_at(bm, vi, lon, lat):
    r = _fetch(bm, _variants(lon, lat)[vi])
    if not r or r.get("s") != 200:
        return []
    try:
        data = json.loads(r.get("t") or "[]")
    except Exception:
        return []
    return geo.as_store_list(data)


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
    print("=== ИМПОРТ: Москва + Московская область ===", flush=True)
    print(f"Точек сетки: {len(pts)} | старт с {start} | в базе сейчас: {_total()}", flush=True)

    bm = BrowserManager()
    new, seen, fail = 0, set(), 0
    try:
        bm.start()
        if not _wait_session(bm):
            return
        vi = _pick_variant(bm)
        if vi is None:
            print("❌ Рабочего адреса списка магазинов нет (все варианты закрыты антиботом).", flush=True)
            print("❌ Импорт не запущен. Единственный оставшийся путь — российский residential-прокси.", flush=True)
            return
        t0 = time.time()
        for i in range(start, len(pts)):
            lon, lat = pts[i]
            rows = _stores_at(bm, vi, lon, lat)
            if rows:
                fail = 0
                new += _save(rows)
                for s in rows:
                    seen.add(str(s.get("sap_code") or s.get("id") or ""))
            else:
                fail += 1
            db.sset("import_idx", str(i + 1))
            if (i + 1) % 25 == 0:
                el = time.time() - t0
                eta = el / max(1, i + 1 - start) * (len(pts) - i - 1)
                print(f"✅ {i+1}/{len(pts)} | новых: {new} | уникальных: {len(seen)} | "
                      f"в базе: {_total()} | ETA {eta/60:.0f} мин", flush=True)
            if (i + 1) % RESTART_EVERY == 0:
                print("♻️ Плановый перезапуск браузера (RAM)", flush=True)
                bm.restart()
                if not _wait_session(bm, 120):
                    break
            if i - start >= 14 and not seen and fail >= 15:
                print("❌ Первые 15 точек пустые — останавливаюсь, чтобы не жечь время.", flush=True)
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
