# scripts/resolve_sap.py v2.1 — резолв OSM→SAP: активное дозревание сессии + диагностика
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
HOME = "https://5ka.ru/"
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


def log(m):
    print(time.strftime("%H:%M:%S ") + str(m), flush=True)


def touch():
    global _last
    _last = time.time()


def _watch():
    while True:
        time.sleep(20)
        if time.time() - _last > 420:
            log("⏱ watchdog: 7 мин без прогресса — аварийный выход")
            os._exit(1)


def leftovers():
    try:
        r = subprocess.run(["pgrep", "-fa", "camoufox|firefox"],
                           capture_output=True, text=True, timeout=8)
        rows = [x for x in (r.stdout or "").splitlines() if x.strip()]
        log(f"браузеров в памяти до старта: {len(rows)}")
        for x in rows[:4]:
            log("   " + x[:110])
        return len(rows)
    except Exception:
        return 0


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


def _probe(p):
    try:
        return p.evaluate(JS, {"u": CAT}) or {}
    except Exception as e:
        return {"s": -1, "t": str(e)[:90]}


def _mature(p):
    r = _probe(p)
    log(f"  проба до навигации: status={r.get('s')}")
    if r.get("s") == 200:
        return True
    for url in (CAT, HOME):
        touch()
        try:
            p.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            log(f"  goto {url[:38]}: {str(e)[:70]}")
        time.sleep(15)
        touch()
        r = _probe(p)
        log(f"  после goto: status={r.get('s')}")
        if r.get("s") == 200:
            return True
    return False


def session(bm, tries=3):
    for t in range(tries):
        touch()
        try:
            p = bm.page
        except Exception as e:
            log(f"браузер не поднялся: {str(e)[:90]}")
            time.sleep(10)
            continue
        time.sleep(20)
        touch()
        if _mature(p):
            log(f"✅ сессия готова (попытка {t+1}/{tries})")
            return p
        try:
            u = p.url or ""
            html = (p.content() or "").lower()
            log(f"  url={u[:70]}")
            log(f"  captcha_html={'captcha' in html} back_location={'back_location' in u}")
            ck = {c.get('name') for c in p.context.cookies()}
            log(f"  cookies: {sorted(x for x in ck if x in ('spid','spjs','spsc','_SPUID'))}")
        except Exception as e:
            log(f"  диагностика недоступна: {str(e)[:70]}")
        if t < tries - 1:
            log("♻️ перезапуск браузера")
            try:
                bm.stop()
            except Exception:
                pass
            time.sleep(12)
    log("❌ сессия не дозрела — резолв невозможен")
    return None


def pick(scope, limit):
    lo_lat, lo_lon, hi_lat, hi_lon = SCOPES[scope]
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(
        """SELECT store_id, address, city, lon, lat FROM stores
           WHERE store_id LIKE 'OSM%' AND lon!=0 AND lat!=0
             AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
           ORDER BY store_id""", (lo_lat, hi_lat, lo_lon, hi_lon)).fetchall()]
    total = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
    c.close()
    if limit:
        rows = rows[:limit]
    return rows, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=list(SCOPES), default="moscow")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", dest="dry", action="store_true")
    ap.add_argument("--probe-only", dest="probe_only", action="store_true")
    ap.add_argument("--kill-leftover", dest="kill", action="store_true")
    a = ap.parse_args()

    threading.Thread(target=_watch, daemon=True).start()
    H = json.loads(db.sget("geo_headers", "{}") or "{}")
    log(f"=== РЕЗОЛВ v2.1 | scope={a.scope} | {'DRY-RUN' if a.dry else 'ЗАПИСЬ'} ===")
    log(f"geo_headers: {'есть' if H else '❌ пусто'} | spuid: {'есть' if db.sget('spuid','') else '❌ нет'}")
    n = leftovers()
    if n and a.kill:
        subprocess.run(["pkill", "-f", "camoufox"], capture_output=True)
        subprocess.run(["pkill", "-f", "firefox"], capture_output=True)
        log("🧹 leftovers убиты, пауза 5с")
        time.sleep(5)
    elif n:
        log("⚠️ есть чужие браузеры — если сессия не дозреет, запусти с --kill-leftover")
    if not H:
        log("❌ нет geo_headers — сначала scripts/probe_osm.py")
        return

    rows, total = pick(a.scope, a.limit)
    log(f"заглушек всего {total} | в области {a.scope} к обработке: {len(rows)}")
    if not rows and not a.probe_only:
        log("нечего резолвить")
        return

    bm = BrowserManager()
    seen, done, fail, cities, skipped = set(), 0, 0, {}, 0
    try:
        p = session(bm)
        if p is None:
            return
        if a.probe_only:
            ok = 0
            for r in rows[:5]:
                touch()
                try:
                    resp = p.evaluate(JS, {"u": f"{BASE}?lon={r['lon']}&lat={r['lat']}", "h": H})
                except Exception as e:
                    resp = {"s": -1, "t": str(e)[:70]}
                touch()
                sap = ""
                try:
                    j = json.loads(resp.get("t") or "null")
                    d = (j[0] if j else None) if isinstance(j, list) else j
                    sap = str((d or {}).get("sap_code") or "")
                except Exception:
                    pass
                log(f"{'✅' if sap else '❌'} {r['store_id']} [{resp.get('s')}] sap={sap or '—'}")
                ok += bool(sap)
                time.sleep(random.uniform(1.5, 2.5))
            log(f"PROBE-ONLY: {ok}/{min(5,len(rows))}")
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
                    log(f"⚠️ пусто подряд {fail} | status={(resp or {}).get('s')} | "
                        f"{str((resp or {}).get('t'))[:110]}")
                if fail >= 40:
                    log("❌ 40 пустых подряд — стоп")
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
                log(f"  {r['store_id']} → {sap} | {city} | {addr[:48]}{' (уже был)' if known else ''}")
            if i % 50 == 0:
                el = time.time() - t0
                log(f"✅ {i}/{len(rows)} | кодов {len(seen)} | привязано {done} | "
                    f"дублей {skipped} | ETA {el/i*(len(rows)-i)/60:.0f} мин")
            time.sleep(random.uniform(1.5, 2.5))

        log("=" * 56)
        log(f"ИТОГ: обработано {done} | уникальных SAP {len(seen)} | уже в базе {skipped} | пусто {fail}")
        log(f"города: {cities}")
        c = db.get_conn()
        left = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
        real = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                            AND store_id NOT LIKE 'OSM%' AND store_id NOT LIKE 'L%'""").fetchone()["c"]
        c.close()
        log(f"осталось заглушек {left} | реальных кодов Πятёрочки {real}")
        log("режим: DRY-RUN (ничего не записано)" if a.dry else "режим: ЗАПИСЬ")
    finally:
        bm.stop()
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        log("=== резолв завершён ===")


if __name__ == "__main__":
    main()
