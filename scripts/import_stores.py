# scripts/import_stores.py v3.2 — правильная стратегия ожидания сессии:
# 1) куки SP → 2) пауза 90 сек → 3) проверка каталога с ретраями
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

# Параметры ожидания сессии
SP_COOKIE_WAIT = 60       # сек на появление куки ServicePipe
SETTLE_WAIT = 90          # сек фиксированной паузы после куки
CATALOG_RETRIES = 5       # попыток проверки каталога
CATALOG_RETRY_PAUSE = 10  # сек между попытками

CAT_PROBE = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"

JS = ('async (u) => { try { const r = await fetch(u, {credentials: "include"}); '
      'return {s: r.status, t: await r.text()}; } catch(e) { return {s: 0, t: String(e)}; } }')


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


def _wait_session(bm: BrowserManager, f: Fetcher) -> bool:
    """
    Стратегия:
    1. Ждём куки ServicePipe (spid, spjs) — до 60 сек
    2. Фиксированная пауза 90 сек — даём сайту сделать внутренние auth/session запросы
    3. Проверяем каталог с ретраями (5 попыток по 10 сек)
    """
    p = bm.page
    
    # 1. Ждём куки
    print("⏳ Жду куки ServicePipe...", flush=True)
    deadline = time.time() + SP_COOKIE_WAIT
    got_cookies = False
    while time.time() < deadline:
        try:
            names = {c.get("name") for c in p.context.cookies()}
            if "spid" in names and "spjs" in names:
                got_cookies = True
                print(f"✅ Куки ServicePipe получены", flush=True)
                break
        except Exception:
            pass
        time.sleep(2)
    
    if not got_cookies:
        print("⚠️ Куки ServicePipe не получены, но продолжаем...", flush=True)
    
    # 2. Фиксированная пауза
    print(f"⏳ Пауза {SETTLE_WAIT} сек (сайт делает внутренние запросы)...", flush=True)
    time.sleep(SETTLE_WAIT)
    
    # 3. Проверка каталога с ретраями
    print("⏳ Проверяю готовность API (каталог)...", flush=True)
    for attempt in range(1, CATALOG_RETRIES + 1):
        try:
            r = p.evaluate(JS, CAT_PROBE)
            if r and r.get("s") == 200:
                print(f"✅ Каталог ответил 200 (попытка {attempt}/{CATALOG_RETRIES})", flush=True)
                return True
            print(f"❌ Каталог: status={r.get('s') if r else 'None'} (попытка {attempt}/{CATALOG_RETRIES})", flush=True)
        except Exception as e:
            print(f"❌ Каталог: ошибка {str(e)[:50]} (попытка {attempt}/{CATALOG_RETRIES})", flush=True)
        
        if attempt < CATALOG_RETRIES:
            time.sleep(CATALOG_RETRY_PAUSE)
    
    return False


def main():
    db.init_schema()
    pts = _grid()
    start = int(db.sget("import_idx", "0") or 0)
    print("=== ИМПОРТ: Москва + Московская область (v3.2) ===", flush=True)
    print(f"Точек сетки: {len(pts)} | старт с {start} | в базе сейчас: {_total()}", flush=True)

    bm = BrowserManager()
    f = Fetcher(bm)
    new, seen, fail = 0, set(), 0
    try:
        bm.start()
        if not _wait_session(bm, f):
            print("❌ Сессия не дозрела — останавливаюсь", flush=True)
            return
        
        t0 = time.time()
        for i in range(start, len(pts)):
            lon, lat = pts[i]
            rows = []
            for u in _variants(lon, lat):
                r = f._api(u)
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
                if not _wait_session(bm, f):
                    print("❌ После рестарта сессия не дозрела — останавливаюсь", flush=True)
                    return
            if i - start >= 14 and not seen and fail >= 15:
                print("❌ Первые 15 точек пустые — останавливаюсь", flush=True)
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
