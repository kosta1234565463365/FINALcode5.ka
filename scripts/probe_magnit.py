# scripts/probe_magnit.py v14.0 — Camoufox: снимаем реальный запрос реестра магазинов
import json
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")

print("=== CAMOUFOX: ПЕРЕХВАТ РЕЕСТРА v14.0 ===", flush=True)

captured = []
responses = []


def on_request(req):
    try:
        u = req.url
        if any(k in u for k in ("stores-facade", "shop_by_point", "stores", "selections")):
            captured.append({
                "method": req.method,
                "url": u,
                "post_data": req.post_data,
                "headers": dict(req.headers),
            })
    except Exception:
        pass


def on_response(resp):
    try:
        u = resp.url
        if "stores-facade/search" in u:
            body = resp.text()
            responses.append({"url": u, "status": resp.status, "body": body[:4000]})
    except Exception:
        pass


browser = None
try:
    from camoufox.sync_api import Camoufox
    print("Camoufox импортирован", flush=True)
    with Camoufox(headless=True) as b:
        ctx = b.new_context(
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            geolocation={"latitude": 55.8830, "longitude": 37.6050},
            permissions=["geolocation"],
        )
        page = ctx.new_page()
        page.on("request", on_request)
        page.on("response", on_response)

        for url in ["https://magnit.ru/shops", "https://magnit.ru/"]:
            print(f"\nоткрываю {url}", flush=True)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception as e:
                print("  goto:", str(e)[:120], flush=True)
            time.sleep(8)
            for sel in ["text=Выбрать", "text=Выберите магазин", "[data-test-id*=shop]",
                        "text=Магазины", "text=Самовывоз"]:
                try:
                    el = page.query_selector(sel)
                    if el:
                        el.click(timeout=5000)
                        print(f"  клик: {sel}", flush=True)
                        time.sleep(6)
                        break
                except Exception:
                    pass
            try:
                page.mouse.wheel(0, 1200)
                time.sleep(4)
            except Exception:
                pass
            if captured:
                break
        ctx.close()
except ImportError as e:
    print("❌ Camoufox недоступен:", str(e)[:160], flush=True)
except Exception as e:
    print("❌ ошибка браузера:", str(e)[:250], flush=True)

print(f"\nперехвачено запросов: {len(captured)}", flush=True)
for i, c in enumerate(captured, 1):
    print(f"\n[{i}] {c['method']} {c['url']}", flush=True)
    if c["post_data"]:
        print("   ТЕЛО:", c["post_data"][:1500], flush=True)
    hd = {k: v for k, v in c["headers"].items()
          if k.lower().startswith("x-") or k.lower() in ("content-type", "authorization", "cookie")}
    print("   ЗАГОЛОВКИ:", json.dumps(hd, ensure_ascii=False)[:900], flush=True)

print(f"\nответов реестра: {len(responses)}", flush=True)
for r in responses[:2]:
    print(f"\n[{r['status']}] {r['url']}", flush=True)
    print(r["body"][:1500], flush=True)

print("\n" + "=" * 56, flush=True)
if any(c["post_data"] and "stores-facade/search" in c["url"] for c in captured):
    print("✅ ТЕЛО РЕЕСТРА ПОЛУЧЕНО — можно повторять обычным HTTP", flush=True)
else:
    print("⚠️ запрос реестра не пойман — нужен другой триггер на странице", flush=True)
