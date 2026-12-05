# scripts/resolve_probe.py v4.0 — принудительное дозревание через顶层-челлендж + сохранение сессии + пути + grep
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


def _probe(p):
    r = p.evaluate(JS, {"u": CAT, "h": {}})
    return bool(r and r.get("s") == 200)


def _restore(p):
    raw = db.sget("sess_dump", "")
    if not raw:
        return
    try:
        d = json.loads(raw)
        if time.time() - d.get("ts", 0) > 6 * 3600:
            return
        p.context.add_cookies(d.get("cookies", []))
        ls = d.get("ls", {})
        if ls:
            p.add_init_script("const o=" + json.dumps(ls) + ";for(const k in o){try{localStorage.setItem(k,o[k])}catch(e){}}")
        print("♻️ Сессия восстановлена из БД", flush=True)
    except Exception:
        pass


def _save(p):
    try:
        d = {"ts": time.time(),
             "cookies": p.context.cookies(),
             "ls": p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}}
        db.sset("sess_dump", json.dumps(d))
        print("💾 Сессия сохранена в БД", flush=True)
    except Exception:
        pass


def _mature(p):
    for round_ in range(3):
        if _probe(p):
            print(f"✅ каталог 200 (круг {round_})", flush=True)
            return True
        try:
            p.goto(CAT, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(15)
        if _probe(p):
            print(f"✅ каталог 200 после顶层-челленджа (круг {round_})", flush=True)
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
        _restore(p)
        print("⏳ Пауза 60 сек...", flush=True)
        time.sleep(60)
        if not _mature(p):
            print("❌ сессия не дозрела даже принудительно", flush=True)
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
        hint = ck.get("5ka_store_id_store") or ls.get("5ka_store_id_store") or ""
        print(f"🔑 server_token: {'есть' if tok else 'НЕТ'} | магазин сайта: {hint}", flush=True)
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
            print("--- GREP JS-бандлов на эндпоинт stores ---", flush=True)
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
        print("=== probe4 завершён ===", flush=True)


if __name__ == "__main__":
    main()
