# scripts/resolve_probe.py v2.0 — v3 требует device_id/токен: достаём из браузера и подставляем
import sys
import json
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
V3 = "https://5d.5ka.ru/api/orders/v3/orders/stores/?lon=37.62&lat=55.75"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,200)}; } catch(e) { return {s:0,t:String(e)}; } }')


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:150].replace("\n", " "), flush=True)
    return s == 200


def main():
    db.init_schema()
    bm = BrowserManager()
    reqs = []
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
        print("--- localStorage ---", flush=True)
        for k, v in ls.items():
            print("  ", k, "=", str(v)[:60], flush=True)
        print("--- cookies ---", flush=True)
        for k, v in ck.items():
            print("  ", k, "=", str(v)[:40], flush=True)

        did = tok = None
        for k, v in list(ls.items()) + list(ck.items()):
            kl = k.lower()
            if "device" in kl and not did:
                did = str(v)
            if ("token" in kl or "auth" in kl) and not tok:
                tok = str(v)
        gen = str(uuid.uuid4())
        cands = []
        if did:
            cands.append(("device_id из storage (query)", V3 + "&device_id=" + did, {}))
            cands.append(("X-Device-Id из storage", V3, {"X-Device-Id": did}))
        cands.append(("device_id query (generated)", V3 + "&device_id=" + gen, {}))
        cands.append(("X-Device-Id (generated)", V3, {"X-Device-Id": gen}))
        cands.append(("device_id header (generated)", V3, {"device_id": gen}))
        if tok:
            cands.append(("X-Device-Id + Bearer", V3, {"X-Device-Id": gen, "Authorization": "Bearer " + tok}))
        found = None
        for name, u, h in cands:
            r = p.evaluate(JS, {"u": u, "h": h})
            if show(name, r):
                found = (u, h)
                db.sset("geo_url", u)
                db.sset("geo_headers", json.dumps(h))
                print("   ^^^ РАБОЧИЙ URL+ЗАГОЛОВКИ сохранены", flush=True)
                break
        if not found:
            print("--- ФАЗА C: перехват ЗАПРОСОВ сайта ---", flush=True)
            p.on("request", lambda r: reqs.append((r.url, dict(r.headers))) if "5d.5ka.ru" in r.url else None)
            try:
                p.get_by_text("Уточните адрес доставки", exact=False).first.click(timeout=6000)
                time.sleep(2)
                p.locator("input:visible").first.fill("Москва, ул Снежная, 16", timeout=8000)
                time.sleep(3)
                try:
                    p.locator("[role=option], [class*=suggest] *, li").first.click(timeout=5000)
                except Exception:
                    p.keyboard.press("Enter")
                time.sleep(10)
            except Exception as e:
                print("❌ UI:", str(e)[:90], flush=True)
            seen = set()
            for u, h in reqs:
                if u in seen:
                    continue
                seen.add(u)
                inter = {k: v for k, v in h.items()
                         if k.startswith("x-") or "device" in k or "auth" in k}
                print("REQ", u[:120], flush=True)
                print("   hdr:", json.dumps(inter, ensure_ascii=False)[:400], flush=True)
            if not reqs:
                print("❌ сайт не сделал запросов к 5d", flush=True)
    finally:
        bm.stop()
        print("=== probe2 завершён ===", flush=True)


if __name__ == "__main__":
    main()
