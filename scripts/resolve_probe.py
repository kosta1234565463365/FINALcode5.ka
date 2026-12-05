# scripts/resolve_probe.py v7.0 — значения X-Tenant-Id / X-Session-Id / X-Capabilities из бандла + проба списка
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
            print(f"✅ каталог 200 (круг {round_})", flush=True)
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

        print("--- GREP заголовков tenant/session/capabilities ---", flush=True)
        nd = p.evaluate("JSON.stringify(window.__NEXT_DATA__||{})") or ""
        names = p.evaluate("performance.getEntriesByType('resource').map(e=>e.name).filter(n=>n.endsWith('.js'))") or []
        sources = [("NEXT_DATA", nd)] + [(n, p.evaluate(JSF, n) or "") for n in names if "/chunks/" in n][:12]
        shown = 0
        for label, txt in sources:
            for m in re.finditer(r'(?i)x-(tenant|session|capabilities)[a-z-]*', txt):
                seg = txt[max(0, m.start() - 200):m.end() + 250]
                print(f"   [{label}] …", seg.replace("\n", " "), "…", flush=True)
                shown += 1
                if shown >= 8:
                    break
            if shown >= 8:
                break
        if not shown:
            print("   (заголовки не найдены явно)", flush=True)

        sess = ck.get("encryptedSessionId") or ls.get("encryptedUniqueWebId") or str(uuid.uuid4())
        combos = [
            ("tenant=5ka + session + cap=delivery", {"X-Tenant-Id": "5ka", "X-Session-Id": sess, "X-Capabilities": "delivery"}),
            ("tenant=5ka + session (без cap)", {"X-Tenant-Id": "5ka", "X-Session-Id": sess}),
            ("tenant=1 + session + cap=delivery", {"X-Tenant-Id": "1", "X-Session-Id": sess, "X-Capabilities": "delivery"}),
            ("tenant=5ka + session=spid", {"X-Tenant-Id": "5ka", "X-Session-Id": ck.get("spid", sess), "X-Capabilities": "delivery"}),
        ]
        for name, h in combos:
            r = p.evaluate(JS, {"u": STORES, "h": h})
            if show(name, r):
                db.sset("geo_url", STORES)
                db.sset("geo_method", "GET")
                db.sset("geo_headers", json.dumps(h))
                db.sset("geo_body", "")
                print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
                break
    finally:
        bm.stop()
        print("=== probe7 завершён ===", flush=True)


if __name__ == "__main__":
    main()
