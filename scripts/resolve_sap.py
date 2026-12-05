# scripts/resolve_sap.py v1.3 — watchdog от зависаний Playwright + лог пустых ответов
import sys
import os
import json
import time
import random
import threading
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
HOME = "https://5ka.ru/"
BASE = "https://5d.5ka.ru/api/orders/v1/orders/stores/"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,600)}; } catch(e) { return {s:0,t:String(e)}; } }')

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


def probe(p):
    try:
        r = p.evaluate(JS, {"u": CAT})
        return bool(r and r.get("s") == 200)
    except Exception:
        return False


def session(bm):
    for k in range(3):
        p = bm.page
        for t in range(4):
            touch()
            time.sleep(20)
            touch()
            if probe(p):
                print(f"✅ сессия готова (инстанс {k+1}/3, проба {t+1}/4)", flush=True)
                return p
            if t == 1:
                try:
                    p.goto(HOME, wait_until="domcontentloaded", timeout=20000)
                except Exception:
                    pass
                touch()
        print(f"♻️ перезапуск браузера {k+1}/3", flush=True)
        touch()
        try:
            bm.restart()
        except Exception:
            pass
        touch()
    return None


def main():
    db.init_schema()
    threading.Thread(target=_watch, daemon=True).start()
    H = json.loads(db.sget("geo_headers", "{}") or "{}")
    if not H:
        print("❌ Нет geo_headers в БД", flush=True)
        return
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(
        "SELECT store_id, address, city, lon, lat FROM stores WHERE store_id LIKE 'OSM%' ORDER BY store_id").fetchall()]
    c.close()
    print(f"=== РЕЗОЛВ SAP-КОДОВ: осталось точек {len(rows)} ===", flush=True)
    bm = BrowserManager()
    seen, done, fail = set(), 0, 0
    try:
        p = session(bm)
        if p is None:
            print("❌ сессия не дозрела", flush=True)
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
                    d = json.loads(resp.get("t") or "null")
                except Exception:
                    d = None
            if isinstance(d, list):
                d = d[0] if d else None
            sap = str((d or {}).get("sap_code") or "").strip()
            if sap:
                addr = str(d.get("shop_address") or r["address"])
                low = addr.lower()
                city = "Московская область" if "обл" in low else ("Москва" if "москва" in low else (r["city"] or "Москва"))
                db.upsert_store(sap, sap, city, addr, r["lon"], r["lat"])
                c = db.get_conn()
                c.execute("UPDATE OR IGNORE user_stores SET store_id=? WHERE store_id=?", (sap, r["store_id"]))
                c.execute("DELETE FROM user_stores WHERE store_id=?", (r["store_id"],))
                c.execute("DELETE FROM stores WHERE store_id=?", (r["store_id"],))
                c.commit()
                c.close()
                seen.add(sap)
                done += 1
                fail = 0
            else:
                fail += 1
                if fail % 10 == 0:
                    st = (resp or {}).get("s")
                    tx = str((resp or {}).get("t"))[:120].replace("\n", " ")
                    print(f"⚠️ пусто подряд {fail} | status={st} | {tx}", flush=True)
            if i % 50 == 0:
                el = time.time() - t0
                eta = el / i * (len(rows) - i)
                print(f"✅ {i}/{len(rows)} | кодов {len(seen)} | привязано {done} | пусто {fail} | ETA {eta/60:.0f} мин", flush=True)
            if i % 400 == 0:
                print("♻️ плановый перезапуск браузера", flush=True)
                touch()
                bm.restart()
                p = session(bm)
                if p is None:
                    print("❌ сессия пропала — стоп", flush=True)
                    return
            if fail >= 40:
                print("❌ 40 пустых подряд — стоп", flush=True)
                return
            time.sleep(random.uniform(1.5, 2.5))
        print(f"✅ ГОТОВО: уникальных кодов {len(seen)} | привязано {done}", flush=True)
    finally:
        bm.stop()
        subprocess.run(["systemctl", "start", "5ka-collector"], capture_output=True)
        print("=== резолв завершён, коллектор возвращён ===", flush=True)


if __name__ == "__main__":
    main()
