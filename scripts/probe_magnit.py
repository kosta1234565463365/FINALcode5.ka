# scripts/probe_magnit.py v2.0 — ищем настоящий API Магнита
import json, re, time, uuid, urllib.request, urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
DEV = str(uuid.uuid4())
RES = []


def req(url, body=None, hdr=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity",
         "Accept-Language": "ru-RU,ru;q=0.9"}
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


def goods_body(size=36, disc=True):
    return {"categoryIDs": [], "onlyDiscount": disc,
            "pagination": {"number": 1, "size": size},
            "shopType": "1", "sortBy": "popularity", "storeCodes": ["303857"]}


H = {"x-app-version": "0.1.0", "x-client-name": "magnit",
     "x-device-id": DEV, "x-device-platform": "Web", "x-device-tag": "disabled",
     "Origin": "https://magnit.ru", "Referer": "https://magnit.ru/"}

print("=== ПРОБА МАГНИТА v2.0 ===", flush=True)

# 1. главная — вытаскиваем реальные адреса API
s, b, dt = req("https://magnit.ru/")
if show("главная magnit.ru", s, b, dt):
    hosts = sorted(set(re.findall(r"https?://([a-zA-Z0-9._-]+\.[a-z]{2,})", b)))
    print("   ХОСТЫ В HTML:", hosts[:25], flush=True)
    paths = sorted(set(re.findall(r"[\"'](/(?:api|gateway|middle|web)[^\"']{0,70})", b)))
    print("   API-ПУТИ:", paths[:20], flush=True)
    keys = sorted(set(re.findall(r"[\"']([a-zA-Z0-9_.-]*(?:apiUrl|apiBase|API_URL|gateway)[a-zA-Z0-9_.-]*)[\"']\s*:\s*[\"']([^\"']{5,90})", b)))
    print("   КЛЮЧИ API:", keys[:10], flush=True)
    nxt = re.findall(r"/_next/static/[a-zA-Z0-9_-]+/_buildManifest\.js", b)
    print("   NEXT:", nxt[:2] or "нет", flush=True)
time.sleep(2)

# 2. главный подозреваемый — middle-api
API = "https://middle-api.magnit.ru"
for path in ("/v3/goods", "/v2/goods", "/v1/goods"):
    s, b, dt = req(API + path, goods_body(), H)
    if show("POST " + API + path, s, b, dt):
        print("   ТЕЛО:", b[:400].replace("\n", " "), flush=True)
        break
    else:
        print("   ответ:", b[:180].replace("\n", " "), flush=True)
    time.sleep(2)

# 3. справочник магазинов
for path in ("/v1/stores", "/v3/stores", "/v1/shops", "/v1/cities"):
    s, b, dt = req(API + path, None, H)
    if show("GET " + API + path, s, b, dt):
        print("   ТЕЛО:", b[:400].replace("\n", " "), flush=True)
        break
    time.sleep(1.5)

# 4. альтернативные хосты
for host in ("https://dostavka.magnit.ru", "https://eda.magnit.ru"):
    s, b, dt = req(host + "/")
    show("живость " + host, s, b, dt)
    time.sleep(1.5)

print("=" * 46, flush=True)
ok = [r for r in RES if r["status"] == 200 and "goods" in r["tag"]]
print("✅✅ API МАГНИТА НАЙДЕН" if ok else "❌ goods не ответил — смотри ХОСТЫ и API-ПУТИ выше", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump(RES, f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
