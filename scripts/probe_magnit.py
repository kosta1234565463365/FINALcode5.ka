# scripts/probe_magnit.py v1.0 — проба Магнита без браузера
import json, time, uuid, urllib.request, urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
DEV = str(uuid.uuid4())
GW = "https://web-gateway.middle-api.magnit.ru"
RES = []


def req(url, body=None, hdr=None):
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if hdr:
        h.update(hdr)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h,
                               method="POST" if body is not None else "GET")
    t = time.time()
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore"), time.time() - t
    except urllib.error.HTTPError as e:
        try:
            txt = e.read().decode("utf-8", "ignore")
        except Exception:
            txt = ""
        return e.code, txt, time.time() - t
    except Exception as e:
        return 0, str(e), time.time() - t


def show(tag, s, body, dt):
    mark = "OK " if s == 200 else "FAIL"
    print(f"[{mark}] {tag} | HTTP {s} | {dt:.1f}s | len={len(body)}", flush=True)
    RES.append({"tag": tag, "status": s, "len": len(body)})
    return s == 200


def items(d):
    if isinstance(d, list):
        return d
    if isinstance(d, dict):
        for k in ("goods", "items", "products", "data", "result", "stores"):
            v = d.get(k)
            if isinstance(v, list) and v:
                return v
            if isinstance(v, dict):
                r = items(v)
                if r:
                    return r
    return []


def analyze(body):
    try:
        d = json.loads(body)
    except Exception:
        print("   не JSON:", body[:150].replace("\n", " "), flush=True)
        return None
    it = items(d)
    if not it:
        print("   ключи:", list(d)[:10] if isinstance(d, dict) else type(d), flush=True)
        print("   тело:", body[:200].replace("\n", " "), flush=True)
        return None
    p = it[0]
    print(f"   записей: {len(it)}", flush=True)
    print("   поля:", list(p)[:16], flush=True)
    price = [k for k in p if any(x in k.lower() for x in ("price", "cost"))]
    stock = [k for k in p if any(x in k.lower() for x in ("stock", "quant", "remain", "avail", "balance"))]
    print("   ЦЕНЫ:", {k: p[k] for k in price[:5]} or "НЕТ", flush=True)
    print("   ОСТАТОК:", {k: p[k] for k in stock[:5]} or "НЕТ", flush=True)
    return {"n": len(it), "price": bool(price), "stock": bool(stock)}


H = {"x-app-version": "0.1.0", "x-client-name": "magnit",
     "x-device-id": DEV, "x-device-platform": "Web", "x-device-tag": "disabled"}


def body(size, disc):
    return {"categoryIDs": [], "onlyDiscount": disc,
            "pagination": {"number": 1, "size": size},
            "shopType": "1", "sortBy": "popularity", "storeCodes": ["303857"]}


print("=== ПРОБА МАГНИТА (plain HTTP, без браузера) ===", flush=True)

s, b, dt = req("https://magnit.ru/")
show("сайт magnit.ru", s, b, dt)
time.sleep(2.5)

for size, disc in ((100, True), (200, True), (100, False)):
    s, b, dt = req(GW + "/v3/goods", body(size, disc), H)
    if show(f"goods size={size} onlyDiscount={disc}", s, b, dt):
        r = analyze(b)
        if r:
            RES[-1].update(r)
    else:
        print("   тело:", b[:180].replace("\n", " "), flush=True)
    time.sleep(2.5)

for u in (GW + "/v1/stores", "https://magnit.ru/api/v1/stores"):
    s, b, dt = req(u)
    if show("справочник " + u.split("//")[1][:40], s, b, dt):
        analyze(b)
    time.sleep(2.5)

print("=" * 46, flush=True)
g = [r for r in RES if r["tag"].startswith("goods") and r["status"] == 200]
if g:
    print("✅✅ МАГНИТ ОТВЕЧАЕТ БЕЗ БРАУЗЕРА", flush=True)
    print("✅ остаток есть" if any(r.get("stock") for r in g) else "⚠️ остатка в ответе НЕТ", flush=True)
    print("✅ цены есть" if any(r.get("price") for r in g) else "⚠️ цен в ответе НЕТ", flush=True)
else:
    print("❌ goods не ответил 200 — пришли вывод целиком", flush=True)

st = [r for r in RES if r["tag"].startswith("справочник") and r["status"] == 200]
print("✅ справочник найден" if st else "⚠️ справочник этими путями не найден — ищем дальше", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump(RES, f, ensure_ascii=False, indent=1)
print("итог сохранён: probe_magnit.json", flush=True)
