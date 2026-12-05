# scripts/resolve_probe.py v3.0 — авторизованные пути списка + grep JS-бандлов сайта на точный эндпоинт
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
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,200)}; } catch(e) { return {s:0,t:String(e)}; } }')
JSF = 'async (u) => { try { const r = await fetch(u); return await r.text(); } catch(e) { return ""; } }'

PATHS = [
    "https://5d.5ka.ru/api/orders/v1/orders/stores/?lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v1/orders/stores/?mode=store&lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v2/orders/stores/?lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v3/stores/?lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v3/orders/stores/list/?lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v1/stores/?lon=37.62&lat=55.75",
]


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:150].replace("\n", " "), flush=True)
    return s == 200


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        bm.start()
        p = bm.page
        print("⏳ Пауза 90 сек (дозревание)...", flush=True)
        time.sleep(90)
        ok = False
        for a in range(1, 6):
            if show(f"проба каталога {a}/5", p.evaluate(JS, {"u": CAT, "h": {}})):
                ok = True
                break
            time.sleep(10)
        if not ok:
            print("❌ сессия не дозрела", flush=True)
            return

        ls = p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}
        ck = {c["name"]: c["value"] for c in p.context.cookies()}
        tok = ls.get("server_token") or ck.get("server_token") or ""
        store_hint = ck.get("5ka_store_id_store") or ls.get("5ka_store_id_store") or ""
        print(f"🔑 server_token: {'есть' if tok else 'НЕТ'} | магазин сайта: {store_hint}", flush=True)
        if store_hint:
            db.sset("site_store_hint", store_hint)
        H = {"X-Device-Id": str(uuid.uuid4())}
        if tok:
            H["Authorization"] = "Bearer " + tok
        found = None
        for u in PATHS:
            r = p.evaluate(JS, {"u": u, "h": H})
            if show(u[21:95], r):
                found = u
                db.sset("geo_url", u)
                db.sset("geo_headers", json.dumps(H))
                print("   ^^^ РАБОЧИЙ URL СПИСКА сохранён", flush=True)
                break
        if not found:
            print("--- GREP JS-бандлов сайта на эндпоинт stores ---", flush=True)
            names = p.evaluate("performance.getEntriesByType('resource').map(e=>e.name).filter(n=>n.endsWith('.js'))") or []
            picks = [n for n in names if "/chunks/" in n and any(k in n for k in ("main", "app", "pages", "index", "webpack"))]
            picks = (picks or names)[:10]
            hits = set()
            for n in picks:
                txt = p.evaluate(JSF, n) or ""
                for m in re.findall(r'["\'`](/api/[a-zA-Z0-9/_{}.-]*stores[a-zA-Z0-9/_{}.-]*)["\'`]', txt):
                    hits.add(m)
                for m in re.findall(r'["\'`](orders/v\d[a-zA-Z0-9/_{}.-]*stores[a-zA-Z0-9/_{}.-]*)["\'`]', txt):
                    hits.add(m)
            for h in sorted(hits):
                print("   найден путь:", h, flush=True)
            if hits:
                db.sset("geo_candidates", json.dumps(sorted(hits)))
            else:
                print("❌ в бандлах путей stores не найдено", flush=True)
    finally:
        bm.stop()
        print("=== probe3 завершён ===", flush=True)


if __name__ == "__main__":
    main()
