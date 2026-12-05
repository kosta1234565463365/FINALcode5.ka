# scripts/resolve_probe.py v10 — перехват запросов через Playwright (все фреймы) + выбор адреса
import sys
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
HOME = "https://5ka.ru/"
STORES = "https://5d.5ka.ru/api/orders/v1/orders/stores/?lon=37.62&lat=55.75"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,250)}; } catch(e) { return {s:0,t:String(e)}; } }')


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:200].replace("\n", " "), flush=True)
    return s == 200


def _probe(p):
    try:
        r = p.evaluate(JS, {"u": CAT})
        return bool(r and r.get("s") == 200)
    except Exception:
        return False


def _mature(p):
    if _probe(p):
        return True
    try:
        p.goto(CAT, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    time.sleep(10)
    if _probe(p):
        return True
    try:
        p.goto(HOME, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    time.sleep(15)
    return _probe(p)


def _get_session(bm):
    for attempt in range(1, 4):
        p = bm.page
        time.sleep(20)
        if _mature(p):
            print(f"✅ каталог 200 (попытка {attempt}/3)", flush=True)
            return p
        print(f"♻️ Перезапуск браузера (попытка {attempt}/3)", flush=True)
        try:
            bm.restart()
        except Exception as e:
            print("❌ перезапуск:", str(e)[:80], flush=True)
    return None


def main():
    db.init_schema()
    bm = BrowserManager()
    reqs = []
    try:
        p = _get_session(bm)
        if p is None:
            print("❌ сессия не дозрела за 3 попытки", flush=True)
            return

        def on_req(r):
            u = r.url
            if "5d.5ka.ru" in u or "/api/" in u:
                try:
                    reqs.append((u, dict(r.headers)))
                except Exception:
                    pass

        p.on("request", on_req)
        try:
            p.goto(HOME, wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
        time.sleep(20)
        print(f"📡 После загрузки главной: {len(reqs)} запросов", flush=True)

        try:
            p.get_by_text("Уточните адрес доставки", exact=False).first.click(timeout=8000)
            print("✅ Открыл выбор адреса", flush=True)
        except Exception as e:
            print("❌ Кнопка адреса:", str(e)[:60], flush=True)
        time.sleep(2)
        try:
            p.locator("input:visible").first.fill("Москва, ул Снежная, 16", timeout=8000)
            print("✅ Адрес вбит", flush=True)
        except Exception as e:
            print("❌ Ввод адреса:", str(e)[:60], flush=True)
        time.sleep(4)
        clicked = False
        for sel in ("[role=option]", "[class*=suggest] li", "[class*=Suggest] div", "li"):
            try:
                p.locator(sel).first.click(timeout=4000)
                clicked = True
                print("✅ Кликнул подсказку:", sel, flush=True)
                break
            except Exception:
                continue
        if not clicked:
            try:
                p.keyboard.press("ArrowDown")
                p.keyboard.press("Enter")
                print("⌨️ ArrowDown + Enter", flush=True)
            except Exception:
                pass
        time.sleep(15)
        print(f"📡 Всего перехвачено: {len(reqs)}", flush=True)

        sets, seen = [], set()
        for u, h in reqs:
            hh = {k: v for k, v in h.items()
                  if k.lower().startswith("x-") or k.lower() == "authorization"}
            if not hh:
                continue
            key = json.dumps(hh, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            sets.append((u, hh))
        for u, hh in sets[:6]:
            print("   ", u[:100], "->", json.dumps(hh, ensure_ascii=False)[:400], flush=True)
        if not sets:
            print("❌ Заголовки не перехвачены. Первые URL для разбора:", flush=True)
            for u, _ in reqs[:15]:
                print("   URL:", u[:120], flush=True)
            return

        for u, hh in sets[:6]:
            h2 = {k: v for k, v in hh.items() if k.lower() not in ("content-type", "content-length", "host")}
            r = p.evaluate(JS, {"u": STORES, "h": h2})
            if show(f"заголовки сайта ({u[:40]})", r):
                db.sset("geo_url", STORES)
                db.sset("geo_method", "GET")
                db.sset("geo_headers", json.dumps(h2))
                db.sset("geo_body", "")
                print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
                return
    finally:
        bm.stop()
        print("=== probe10 завершён ===", flush=True)


if __name__ == "__main__":
    main()
