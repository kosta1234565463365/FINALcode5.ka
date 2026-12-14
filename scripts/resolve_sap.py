# scripts/resolve_sap.py v2.0 — резолв OSM→SAP: фильтр региона, город из адреса, дедубль, dry-run
import argparse
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
BASE = "https://5d.5ka.ru/api/orders/v1/orders/stores/"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,600)}; } catch(e) { return {s:0,t:String(e)}; } }')

SCOPES = {
    "moscow": (55.55, 37.30, 55.95, 37.95),
    "mo": (54.80, 35.20, 56.90, 40.20),
    "all": (-90.0, -180.0, 90.0, 180.0),
}
REGIONS = {
    "московская": "Московская область", "владимирская": "Владимирская область",
    "рязанская": "Рязанская область", "тверская": "Тверская область",
    "калужская": "Калужская область", "тульская": "Тульская область",
    "смоленская": "Смоленская область", "ярославская": "Ярославская область",
    "ивановская": "Ивановская область", "костромская": "Костромская область",
    "липецкая": "Липецкая область", "воронежская": "Воронежская область",
    "белгородская": "Белгородская область", "орловская": "Орловская область",
    "брянская": "Брянская область", "курская": "Курская область",
    "тамбовская": "Тамбовская область", "нижегородская": "Нижегородская область",
}
_last = time.time()


def touch():
    global _last
    _last = time.time()


def _watch():
    while True:
        time.sleep(20)
        if time.time() - _last > 300:
            print("⏱ watchdog: 5 мин без прогресса — аварийный выход", flush=True)
            os._exit(1)


def norm(s):
    return (s or "").lower().replace("ё", "е").strip()


def city_of(addr, fallback=""):
    a = norm(addr)
    if not a:
        return fallback or "Москва"
    if a.startswith("г москва") or a.startswith("москва,") or a == "москва":
        return "Москва"
    for key, val in REGIONS.items():
        if key + " обл" in a:
            return val
    m = re.search(r"\bг\s+([а-я\-]+)", a)
    if m:
        return m.group(1).capitalize()
    return fallback or "Москва"


def probe(p):
    try:
        r = p.evaluate(JS, {"u": CAT})
        return bool(r and r.get("s") == 200)
    except Exception:
        return False


def session(bm):
    p = bm.page
    for t in range(3):
        touch()
        time.sleep(20)
        touch()
        if probe(p):
            print(f"✅ сессия готова (проба {t+1}/3)", flush=True)
            return p
    print("❌ сессия не дозрела за 3 пробы — выход", flush=True)
    return None


def pick(scope):
    lo_lat, lo_lon, hi_lat, hi_lon = SCOPES[scope]
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(
        """SELECT store_id, address, city, lon, lat FROM stores
           WHERE store_id LIKE 'OSM%' AND lon!=0 AND lat!=0
             AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
           ORDER BY store_id""", (lo_lat, hi_lat, lo_lon, hi_lon)).fetchall()]
    total = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
    c.close()
    return rows, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=list(SCOPES), default="mo")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", dest="dry", action="store_true")
    a = ap.parse_args()

    db.init_schema()
    threading.Thread(target=_watch, daemon=True).start()
    H = json.loads(db.sget("geo_headers", "{}") or "{}")
    if not H:
        print("❌ нет geo_headers в БД — сначала scripts/probe_osm.py", flush=True)
        return

    rows, total = pick(a.scope)
    if a.limit:
        rows = rows[:a.limit]
    print(f"=== РЕЗОЛВ OSM→SAP v2.0 | scope={a.scope} | {'DRY-RUN' if a.dry else 'ЗАПИСЬ'} ===", flush=True)
    print(f"заглушек всего: {total} | в области {a.scope}: {len(rows)} | к обработке: {len(rows)}", flush=True)
    if not rows:
        print("нечего резолвить", flush=True)
        return

    bm = BrowserManager()
    seen, done, fail, cities, skipped = set(), 0, 0, {}, 0
    try:
        p = session(bm)
        if p is None:
            return
        t0 = time.time()
        for i, r in enumerate(rows, 1):
            touch()
            try:
                resp = p.evaluate(JS, {"u": f"{BASE}?lon={r['lon']}&lat={r['lat']}", "h": H})
            except Exception:
                resp = None
            touch()
            d = None
            if resp and resp.get("s") == 200:
                try:
                    j = json.loads(resp.get("t") or "null")
                    d = (j[0] if j else None) if isinstance(j, list) else j
                except Exception:
                    d = None
            sap = str((d or {}).get("sap_code") or "").strip()
            if not sap:
                fail += 1
                if fail % 10 == 0:
                    print(f"⚠️ пусто подряд {fail} | status={(resp or {}).get('s')} | "
                          f"{str((resp or {}).get('t'))[:110]}", flush=True)
                if fail >= 40:
                    print("❌ 40 пустых подряд — стоп", flush=True)
                    return
                time.sleep(random.uniform(1.5, 2.5))
                continue

            addr = str(d.get("shop_address") or r["address"])
            city = city_of(d.get("store_city") or addr, r["city"])
            cities[city] = cities.get(city, 0) + 1
            known = db.get_store(sap)
            if known:
                skipped += 1
            if not a.dry:
                if not known:
                    db.upsert_store(sap, sap, city, addr, r["lon"], r["lat"])
                c = db.get_conn()
                c.execute("UPDATE OR IGNORE user_stores SET store_id=? WHERE store_id=?", (sap, r["store_id"]))
                c.execute("DELETE FROM user_stores WHERE store_id=?", (r["store_id"],))
                c.execute("DELETE FROM stores WHERE store_id=?", (r["store_id"],))
                c.execute("DELETE FROM settings WHERE k=?", ("discover:" + r["store_id"],))
                c.commit()
                c.close()
            seen.add(sap)
            done += 1
            fail = 0
            if i <= 10 or i % 25 == 0:
                print(f"  {r['store_id']} → {sap} | {city} | {addr[:52]}"
                      f"{' (уже был)' if known else ''}", flush=True)
            if i % 50 == 0:
                el = time.time() - t0
                eta = el / i * (len(rows) - i)
                print(f"✅ {i}/{len(rows)} | кодов {len(seen)} | привязано {done} | "
                      f"дублей {skipped} | ETA {eta/60:.0f} мин", flush=True)
            time.sleep(random.uniform(1.5, 2.5))

        print("\n" + "=" * 56, flush=True)
        print(f"ИТОГ: обработано {done} | уникальных SAP {len(seen)} | "
              f"уже в базе {skipped} | пусто {fail}", flush=True)
        print(f"города: {cities}", flush=True)
        c = db.get_conn()
        left = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
        real = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                            AND store_id NOT LIKE 'OSM%' AND store_id NOT LIKE 'L%'""").fetchone()["c"]
        c.close()
        print(f"осталось заглушек: {left} | реальных кодов Πятёрочки: {real}", flush=True)
        print("режим: DRY-RUN (ничего не записано)" if a.dry else "режим: ЗАПИСЬ", flush=True)
    finally:
        bm.stop()
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        print("=== резолв завершён ===", flush=True)


if __name__ == "__main__":
    main()
