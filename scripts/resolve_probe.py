# scripts/resolve_probe.py v6.0 — не подменяем свежие куки; восстановление только localStorage при неудаче
import sys
import json
import time
import re
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
HOME = "https://5ka.ru/"
STORES = "https://5d.5ka.ru/api/orders/v1/orders/stores/"
JS = ('async (a) => { try { const r = await fetch(a.u, {method:a.m||"GET", credentials:"include", '
      'headers:a.h||{}, body:a.b?JSON.stringify(a.b):undefined}); '
      'return {s:r.status, t:(await r.text()).slice(0,200)}; } catch(e) { return {s:0,t:String(e)}; } }')
JSF = 'async (u) => { try { const r = await fetch(u); return await r.text(); } catch(e) { return ""; } }'


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:150].replace("\n", " "), flush=True)
    return s == 200


def _probe(p):
    r = p.evaluate(JS, {"u": CAT})
    return bool(r and r.get("s") == 200)


def _restore_ls(p):
    raw = db.sget("sess_dump", "")
    if not raw:
        return False
    try:
        d = json.loads(raw)
        if time.time() - d.get("ts", 0) > 6 * 3600:
            return False
        ls = d.get("ls", {})
        if not ls:
            return False
        p.add_init_script("const o=" + json.dumps(ls) + ";for(const k in o){try{localStorage.setItem(k,o[k])}catch(e){}}")
        p.reload(wait_until="domcontentloaded", timeout=45000)
        print("♻️ localStorage восстановлен, страница перезагружена", flush=True)
        return True
    except Exception:
        return False


def _save(p):
    try:
        d = {"ts": time.time(),
             "cookies": p.context.cookies(),
             "ls": p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}}
        db.sset("sess_dump", json.dumps(d))
        print("💾 Сессия сохранена", flush=True)
    except Exception:
        pass


def _mature(p):
    if _probe(p):
        print("✅ каталог 200 (свежие куки)", flush=True)
        return True
    if _restore_ls(p):
        time.sleep(15)
        if _probe(p):
            print("✅ каталог 200 (после восстановления localStorage)", flush=True)
            return True
    for round_ in range(3):
        try:
            p.goto(CAT, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(15)
        if _probe(p):
            print(f"✅ каталог 200 (顶层-челлендж, круг {round_})", flush=True)
            return True
        try:
            p.goto(HOME, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(30)
    return False


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        bm.start()
        p = bm.page
        time.sleep(20)
        if not _mature(p):
            print("❌ сессия не дозрела", flush=True)
            return
        _save(p)
        try:
            p.goto(HOME, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(10)
        ls = p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}
        ck = {c["name"]: c["value"] for c in p.context.cookies()}
        tok = ls.get("server_token") or ck.get("server_token") or ""
        H = {"X-Device-Id": str(uuid.uuid4())}
        if tok:
            H["Authorization"] = "Bearer " + tok
        HJ = dict(H)
        HJ["Content-Type"] = "application/json"

        print("--- КОНТЕКСТ ВЫЗОВА orders/stores В БАНДЛЕ ---", flush=True)
        names = p.evaluate("performance.getEntriesByType('resource').map(e=>e.name).filter(n=>n.endsWith('.js'))") or []
        picks = [n for n in names if "/chunks/" in n]
        shown = 0
        for n in picks:
            txt = p.evaluate(JSF, n) or ""
            if "orders/v1/orders/stores" not in txt:
                continue
            for m in re.finditer(r'orders/v1/orders/stores', txt):
                seg = txt[max(0, m.start() - 300):m.end() + 300]
                print("   …", seg.replace("\n", " "), "…", flush=True)
                shown += 1
                if shown >= 3:
                    break
            if shown >= 3:
                break
        if not shown:
            print("   (контекст не найден в загруженных чанках)", flush=True)

        print("--- ВАРИАНТЫ ЗАПРОСА СПИСКА ---", flush=True)
        cands = [
            ("GET longitude/latitude", STORES + "?longitude=37.62&latitude=55.75", "GET", H, None),
            ("GET point=lon,lat", STORES + "?point=37.62,55.75", "GET", H, None),
            ("POST lon/lat", STORES, "POST", HJ, {"lon": 37.62, "lat": 55.75}),
            ("POST coordinates[]", STORES, "POST", HJ, {"coordinates": [37.62, 55.75]}),
            ("POST latitude/longitude", STORES, "POST", HJ, {"latitude": 55.75, "longitude": 37.62}),
        ]
        for name, u, m, h, b in cands:
            r = p.evaluate(JS, {"u": u, "m": m, "h": h, "b": b})
            if show(name, r):
                db.sset("geo_url", u)
                db.sset("geo_method", m)
                db.sset("geo_headers", json.dumps(h))
                db.sset("geo_body", json.dumps(b) if b else "")
                print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
                break
    finally:
        bm.stop()
        print("=== probe6 завершён ===", flush=True)


if __name__ == "__main__":
    main()
