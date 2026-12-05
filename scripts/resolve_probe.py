# scripts/resolve_probe.py v8.0 — полный набор заголовков как у сайта (TC5 regex + session/device + capabilities)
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
STORES = "https://5d.5ka.ru/api/orders/v1/orders/stores/?lon=37.62&lat=55.75"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,250)}; } catch(e) { return {s:0,t:String(e)}; } }')
JSF = 'async (u) => { try { const r = await fetch(u); return await r.text(); } catch(e) { return ""; } }'


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:200].replace("\n", " "), flush=True)
    return s == 200


def _probe(p):
    r = p.evaluate(JS, {"u": CAT})
    return bool(r and r.get("s") == 200)


def _mature(p):
    if _probe(p):
        print("✅ каталог 200 (свежие куки)", flush=True)
        return True
    for round_ in range(3):
        try:
            p.goto(CAT, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(15)
        if _probe(p):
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
        ck = {c["name"]: c["value"] for c in p.context.cookies()}
        ls = p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}
        tok = ls.get("server_token") or ck.get("server_token") or ""
        sess = ck.get("encryptedSessionId") or ls.get("encryptedUniqueWebId") or ""
        dev = ls.get("encryptedUniqueWebId") or ""
        names = p.evaluate("performance.getEntriesByType('resource').map(e=>e.name).filter(n=>n.endsWith('.js'))") or []
        app = [n for n in names if "/pages/_app-" in n]
        txt = p.evaluate(JSF, app[0]) if app else ""
        tc5 = ""
        for pat in (r'TC5\s*[:=]\s*"([^"]+)"', r"TC5\s*[:=]\s*'([^']+)'"):
            m = re.search(pat, txt or "")
            if m:
                tc5 = m.group(1)
                break
        print(f"🔑 TC5 = {tc5 or 'НЕ НАЙДЕНА'}", flush=True)
        if not tc5:
            tc5 = "5ka"
        base = {
            "X-TENANT-ID": tc5,
            "X-SESSION-ID": sess,
            "X-DEVICE-ID": dev,
            "X-PLATFORM": "webapp",
            "X-APP-VERSION": "0.1.1.dev",
            "X-PACKAGE-NAME": "ru.pyaterochka.app.browser.debug",
        }
        for cap in (f"tenant={tc5};OS=Web;", "OS=webapp/", ""):
            h = dict(base)
            h["x-capabilities"] = cap
            r = p.evaluate(JS, {"u": STORES, "h": h})
            if show(f"cap={cap}", r):
                db.sset("geo_url", STORES)
                db.sset("geo_method", "GET")
                db.sset("geo_headers", json.dumps(h))
                db.sset("geo_body", "")
                print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
                return
        h = dict(base)
        h["x-capabilities"] = f"tenant={tc5};OS=Web;"
        if tok:
            h["Authorization"] = "Bearer " + tok
        r = p.evaluate(JS, {"u": STORES, "h": h})
        if show("с Bearer", r):
            db.sset("geo_url", STORES)
            db.sset("geo_method", "GET")
            db.sset("geo_headers", json.dumps(h))
            db.sset("geo_body", "")
            print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
    finally:
        bm.stop()
        print("=== probe8 завершён ===", flush=True)


if __name__ == "__main__":
    main()
