# scripts/resolve_probe.py v1.0 — бесплатный перехват рабочего URL списка магазинов на дозревшей сессии
import sys
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (u) => { try { const r = await fetch(u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,200)}; } catch(e) { return {s:0,t:String(e)}; } }')

VARIANTS = [
    "https://5d.5ka.ru/api/orders/v1/orders/stores/?mode=store&lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v1/orders/stores/?lon=37.62&lat=55.75&limit=50",
    "https://5d.5ka.ru/api/orders/v3/orders/stores/?lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/orders/v3/orders/stores/?mode=store&lon=37.62&lat=55.75",
    "https://5d.5ka.ru/api/catalog/v2/stores/?lon=37.62&lat=55.75",
]


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:140].replace("\n", " "), flush=True)
    return s == 200


def main():
    db.init_schema()
    bm = BrowserManager()
    hits = []
    try:
        bm.start()
        p = bm.page
        print("⏳ Пауза 90 сек (дозревание сессии)...", flush=True)
        time.sleep(90)
        ok = False
        for a in range(1, 6):
            r = p.evaluate(JS, CAT)
            if show(f"проба каталога {a}/5", r):
                ok = True
                break
            time.sleep(10)
        if not ok:
            print("❌ Сессия не дозрела — перехват невозможен", flush=True)
            return
        print("--- ФАЗА B: варианты гео-URL ---", flush=True)
        for vi, u in enumerate(VARIANTS):
            if show(u[21:95], p.evaluate(JS, u)):
                db.sset("geo_variant", str(vi))
                db.sset("geo_url", u)
                print("   ^^^ РАБОЧИЙ URL СПИСКА (сохранён)", flush=True)
        print("--- ФАЗА C: перехват запроса самого сайта ---", flush=True)

        def on_resp(r):
            ul = r.url.lower()
            if any(k in ul for k in ("stores", "pickup", "geo", "address")):
                hdr = {}
                body = ""
                try:
                    hdr = {k: v for k, v in r.request().headers.items()
                           if k.startswith("x-") or k in ("authorization", "accept", "referer", "content-type")}
                    if r.status == 200:
                        body = r.text()[:200]
                except Exception:
                    pass
                hits.append((r.status, r.url, hdr, body))

        p.on("response", on_resp)
        clicked = False
        for sel in ("Уточните адрес доставки", "Доставка", "Адрес"):
            try:
                p.get_by_text(sel, exact=False).first.click(timeout=6000)
                clicked = True
                print("✅ Открыл выбор адреса:", sel, flush=True)
                break
            except Exception:
                continue
        if clicked:
            time.sleep(3)
            try:
                p.locator("input:visible").first.fill("Москва, ул Снежная, 16", timeout=8000)
                print("✅ Адрес вбит", flush=True)
                time.sleep(2)
                p.keyboard.press("Enter")
            except Exception as e:
                print("❌ ввод адреса:", str(e)[:90], flush=True)
            time.sleep(12)
        else:
            print("❌ выбор адреса не открылся", flush=True)
            time.sleep(5)
        print("--- ПЕРЕХВАЧЕНО ---", flush=True)
        seen = set()
        for s, u, hdr, body in hits:
            if u in seen:
                continue
            seen.add(u)
            print(("✅" if s == 200 else "❌"), s, u[:150], flush=True)
            if s == 200:
                db.sset("geo_captured_url", u)
                if hdr:
                    print("   заголовки:", json.dumps(hdr, ensure_ascii=False)[:400], flush=True)
                if body:
                    print("   тело:", body.replace("\n", " ")[:160], flush=True)
        if not hits:
            print("❌ сайт не сделал ни одного запроса магазинов", flush=True)
    finally:
        bm.stop()
        print("=== probe завершён ===", flush=True)


if __name__ == "__main__":
    main()
