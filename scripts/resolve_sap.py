# scripts/resolve_sap.py v2.2 — резолв OSM→SAP: без перезапусков, флаг SP-блока, пачки, cooldown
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


def blocked_until() -> int:
    try:
        return int(db.sget("sp_block_until", "0") or 0)
    except Exception:
        return 0


def set_block(sec: int, why: str):
    until = db.now_ts() + max(0, int(sec))
    db.sset("sp_block_until", str(until))
    db.sset("sp_block_why", why)
    log(f"🧊 SP-блок выставлен на {sec//60} мин: {why}")
    log(f"   следующий запуск не раньше {time.strftime('%H:%M', time.localtime(until))}")


def clear_block():
    db.sset("sp_block_until", "0")
    db.sset("sp_block_why", "")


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


def _challenged(p) -> bool:
    try:
        u = p.url or ""
        if "back_location" in u or "hcheck" in u:
            return True
        return "captcha" in (p.content() or "").lower()
    except Exception:
        return False


def session(bm, cooldown):
    """ОДНА попытка. Никаких перезапусков — они эскалируют блок IP."""
    touch()
    try:
        p = bm.page
    except Exception as e:
        log(f"браузер не поднялся: {str(e)[:90]}")
        set_block(cooldown, "браузер не стартовал")
        return None
    time.sleep(25)
    touch()
    r = _probe(p)
    log(f"проба: status={r.get('s')}")
    if r.get("s") == 200:
        clear_block()
        log("✅ сессия готова")
        return p
    if _challenged(p) or r.get("s") == 403:
        try:
            log(f"  url={(p.url or '')[:80]}")
        except Exception:
            pass
        log("🔴 ЧЕЛЛЕНДЖ ServicePipe — останавливаюсь БЕЗ перезапусков")
        set_block(cooldown, "челлендж ServicePipe")
        return None
    log(f"❌ сессия не готова (status={r.get('s')}) — пауза, без перезапуска")
    set_block(cooldown // 2, f"status={r.get('s')}")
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


def status(scope):
    u = blocked_until()
    left = max(0, u - db.now_ts())
    log(f"SP-блок: {'АКТИВЕН ещё ' + str(left//60) + ' мин' if left else 'нет'}"
        f"{' | причина: ' + db.sget('sp_block_why','') if left else ''}")
    c = db.get_conn()
    osm = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
    real = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                        AND store_id NOT LIKE 'OSM%' AND store_id NOT LIKE 'L%'""").fetchone()["c"]
    c.close()
    rows, _ = pick(scope, 0)
    log(f"заглушек OSM: {osm} | реальных кодов Πятёрочки: {real}")
    log(f"в области {scope}: {len(rows)} | пачка по умолчанию 80 ≈ {80*2//60} мин")
    if len(rows):
        log(f"пачек до конца: ~{(len(rows)+79)//80} (между пачками пауза ≥30 мин)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=list(SCOPES), default="moscow")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=80, help="максимум точек за один запуск")
    ap.add_argument("--cooldown", type=int, default=3600, help="сек блокировки при челлендже")
    ap.add_argument("--rest", type=int, default=1800, help="сек паузы после успешной пачки")
    ap.add_argument("--dry-run", dest="dry", action="store_true")
    ap.add_argument("--probe-only", dest="probe_only", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--force", action="store_true", help="игнорировать SP-блок (опасно)")
    a = ap.parse_args()

    if a.status:
        log("=== РЕЗОЛВ v2.2 · СТАТУС ===")
        status(a.scope)
        return

    threading.Thread(target=_watch, daemon=True).start()
    u = blocked_until()
    left = max(0, u - db.now_ts())
    if left and not a.force:
        log(f"🧊 SP-блок активен ещё {left//60} мин ({db.sget('sp_block_why','')})")
        log("   запуск отменён — долбить заблокированный IP нельзя. Жди или --force")
        return

    H = json.loads(db.sget("geo_headers", "{}") or "{}")
    if not H:
        log("❌ нет geo_headers — сначала scripts/probe_osm.py")
        return
    rows, total = pick(a.scope, a.limit or a.batch)
    log(f"=== РЕЗОЛВ v2.2 | scope={a.scope} | {'DRY-RUN' if a.dry else 'ЗАПИСЬ'} ===")
    log(f"заглушек всего {total} | в этой пачке: {len(rows)}")
    if not rows and not a.probe_only:
        log("нечего резолвить")
        return

    bm = BrowserManager()
    seen, done, fail, cities, skipped = set(), 0, 0, {}, 0
    try:
        p = session(bm, a.cooldown)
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
            if _challenged(p):
                log("🔴 челлендж появился в середине пачки — стоп")
                set_block(a.cooldown, "челлендж во время прогона")
                break
            try:
                resp = p.evaluate(JS, {"u": f"{BASE}?lon={r['lon']}&lat={r['lat']}", "h": H})
            except Exception:
                resp = None
            touch()
            if (resp or {}).get("s") == 403:
                log("🔴 403 от ServicePipe — стоп")
                set_block(a.cooldown, "403 во время прогона")
                break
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
                    log(f"⚠️ пусто подряд {fail} | status={(resp or {}).get('s')}")
                if fail >= 25:
                    log("❌ 25 пустых подряд — стоп, пауза")
                    set_block(a.rest, "25 пустых подряд")
                    break
                time.sleep(random.uniform(1.5, 2.5))
                continue

            addr = str(d.get("shop_address") or r["address"])
            city = city_of(d.get("store_city") or addr, r["city"])
            cities[city] = cities.get(city, 0) + 1
            known = db.get_store(sap)
            if known:
                skipped += 1
            if not a.dry:
                # координаты из ответа API приоритетнее приблизительного геокода placeholder'а;
                # существующему магазину не перезаписываем координаты геокодом, если API их не дал
                api_lon = d.get("lon") or d.get("longitude")
                api_lat = d.get("lat") or d.get("latitude")
                if not known:
                    db.upsert_store(sap, sap, city, addr, float(api_lon or r["lon"]), float(api_lat or r["lat"]))
                elif api_lon and api_lat:
                    db.upsert_store(sap, sap, city, addr, float(api_lon), float(api_lat))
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
            if i <= 5 or i % 20 == 0:
                log(f"  {r['store_id']} → {sap} | {city} | {addr[:44]}{' (уже был)' if known else ''}")
            time.sleep(random.uniform(1.5, 2.5))

        log("=" * 56)
        log(f"ИТОГ пачки: обработано {done} | уникальных SAP {len(seen)} | "
            f"уже в базе {skipped} | пусто {fail} | {(time.time()-t0)/60:.1f} мин")
        log(f"города: {cities}")
        status(a.scope)
        if done and not blocked_until():
            set_block(a.rest, "плановая пауза после пачки")
        log("режим: DRY-RUN (ничего не записано)" if a.dry else "режим: ЗАПИСЬ")
    finally:
        bm.stop()
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        log("=== резолв завершён ===")


if __name__ == "__main__":
    main()
