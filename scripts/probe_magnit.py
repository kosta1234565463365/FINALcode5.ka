# scripts/probe_magnit.py v15.0 — реестр через webgate BFF: все магазины Москвы
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")

print("=== РЕЕСТР ЧЕРЕЗ WEBGATE v15.0 ===", flush=True)

BASE = "https://magnit.ru/webgate"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:158.0) Gecko/20100101 Firefox/158.0"
DEV = "probe-0001-abcd-efgh"
TYPES = ["MM", "GM", "DG", "MO", "ME", "MC", "DARKSTORE", "MM_MINI", "ZARYAD"]


def raw(method, path, body=None, query=None):
    url = BASE + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    hd = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Content-Type": "application/json",
        "Origin": "https://magnit.ru",
        "Referer": "https://magnit.ru/",
        "x-app-version": "2026.12.11-17.15",
        "x-client-name": "magnit",
        "x-device-id": DEV,
        "x-device-platform": "Web",
        "x-device-tag": "disabled",
        "x-magnit-bff": "1",
        "x-platform-version": "Windows Firefox 158",
    }
    try:
        req = urllib.request.Request(url, data=data, headers=hd, method=method)
        with urllib.request.urlopen(req, timeout=25) as r:
            t = r.read().decode("utf-8", "ignore")
            try:
                return r.status, json.loads(t)
            except Exception:
                return r.status, t
    except urllib.error.HTTPError as e:
        t = e.read().decode("utf-8", "ignore")
        try:
            return e.code, json.loads(t)
        except Exception:
            return e.code, t
    except Exception as e:
        return 0, str(e)[:150]


def brief(lbl, st, js, n=300):
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{lbl:<42} [{st}] ERR {str(js['message'])[:n]}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{lbl:<42} [{st}] {str(js)[:120]}", flush=True)
        return None
    keys = sorted(js.keys())
    items = js.get("items") or js.get("data") or []
    if isinstance(items, dict):
        items = items.get("items") or []
    cnt = len(items) if isinstance(items, list) else "?"
    total = js.get("totalCount") or js.get("total")
    print(f"{lbl:<42} [{st}] ✅ items={cnt} total={total} ключи={keys[:8]}", flush=True)
    if items and isinstance(items, list) and len(items) > 0:
        print("   первый:", json.dumps(items[0], ensure_ascii=False)[:400], flush=True)
    return js


print("\n── 1. МОСКВА ЦЕНТР (из перехвата) ──", flush=True)
b = {"filters": {"geo": {"typeName": "box",
                          "leftTopPoint": {"latitude": 55.76174828751764, "longitude": 37.63347686767577},
                          "rightBottomPoint": {"latitude": 55.75825163374118, "longitude": 37.6465231323242}},
                 "storeTypeListV2": TYPES}}
st, js = raw("POST", "/v1/stores-facade/search", body=b)
brief("MSK центр box", st, js)
time.sleep(1.3)

print("\n── 2. МОСКВА СЕВЕР (широкий box) ──", flush=True)
b = {"filters": {"geo": {"typeName": "box",
                          "leftTopPoint": {"latitude": 55.92, "longitude": 37.5},
                          "rightBottomPoint": {"latitude": 55.80, "longitude": 37.7}},
                 "storeTypeListV2": TYPES}}
st, js = raw("POST", "/v1/stores-facade/search", body=b)
brief("MSK север 0.12°×0.2°", st, js)
time.sleep(1.3)

print("\n── 3. DETAIL С ПАГИНАЦИЕЙ ──", flush=True)
b = {"filters": {"geo": {"typeName": "box",
                          "leftTopPoint": {"latitude": 55.92, "longitude": 37.5},
                          "rightBottomPoint": {"latitude": 55.80, "longitude": 37.7}},
                 "storeTypeListV2": TYPES},
     "pagination": {"offset": 0, "size": 50},
     "sorting": {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}}
st, js = raw("POST", "/v1/stores-facade/search/detail", body=b)
brief("MSK север detail", st, js)
time.sleep(1.3)

print("\n── 4. КРАСНОДАР (проверка) ──", flush=True)
b = {"filters": {"geo": {"typeName": "box",
                          "leftTopPoint": {"latitude": 45.08, "longitude": 38.95},
                          "rightBottomPoint": {"latitude": 45.02, "longitude": 39.02}},
                 "storeTypeListV2": TYPES}}
st, js = raw("POST", "/v1/stores-facade/search", body=b)
brief("Краснодар box", st, js)
time.sleep(1.3)

print("\n── 5. С deliveryTypeList ──", flush=True)
for dt in [["DELIVERY_TYPE_PICKUP"], ["DELIVERY_TYPE_OFFLINE"], ["DELIVERY_TYPE_DELIVERY"]]:
    b = {"filters": {"geo": {"typeName": "box",
                              "leftTopPoint": {"latitude": 55.92, "longitude": 37.5},
                              "rightBottomPoint": {"latitude": 55.80, "longitude": 37.7}},
                     "deliveryTypeList": dt,
                     "storeTypeListV2": TYPES}}
    st, js = raw("POST", "/v1/stores-facade/search", body=b)
    brief(f"MSK {dt[0][14:]}", st, js, 150)
    time.sleep(1.2)

print("\n" + "=" * 56, flush=True)
print("ищем: items>0 или totalCount>0", flush=True)
