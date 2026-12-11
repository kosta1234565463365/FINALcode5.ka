# scripts/probe_magnit.py v16.0 — реестр webgate: распаковка ответа + все магазины
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

sys.path.insert(0, "/opt/5ka_bot")

print("=== РЕЕСТР WEBGATE v16.0 ===", flush=True)

BASE = "https://magnit.ru/webgate"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:158.0) Gecko/20100101 Firefox/158.0"
DEV = "ad92c6a5-2ef5-4589-8d87-ae2f0cef3aa9"
TYPES = ["MM", "GM", "DG", "MO", "ME", "MC", "DARKSTORE", "MM_MINI", "ZARYAD"]


def unpack(b, enc):
    enc = (enc or "").lower()
    if "gzip" in enc or b[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(b)
        except Exception:
            pass
    if "deflate" in enc:
        for w in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                return zlib.decompress(b, w)
            except Exception:
                pass
    if "br" in enc:
        try:
            import brotli
            return brotli.decompress(b)
        except Exception:
            pass
    for w in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return zlib.decompress(b, w)
        except Exception:
            pass
    try:
        import brotli
        return brotli.decompress(b)
    except Exception:
        pass
    return b


def raw(method, path, body=None):
    url = BASE + path
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    hd = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Content-Type": "application/json",
        "Origin": "https://magnit.ru",
        "Referer": "https://magnit.ru/shops",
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
        with urllib.request.urlopen(req, timeout=30) as r:
            b = unpack(r.read(), r.headers.get("Content-Encoding"))
            t = b.decode("utf-8", "ignore")
            try:
                return r.status, json.loads(t)
            except Exception:
                return r.status, t[:300]
    except urllib.error.HTTPError as e:
        b = unpack(e.read(), e.headers.get("Content-Encoding") if e.headers else None)
        t = b.decode("utf-8", "ignore")
        try:
            return e.code, json.loads(t)
        except Exception:
            return e.code, t[:300]
    except Exception as e:
        return 0, str(e)[:150]


def extract(js):
    if not isinstance(js, dict):
        return [], None
    items = js.get("items")
    if isinstance(items, dict):
        items = items.get("items") or []
    if not isinstance(items, list):
        items = js.get("data") or js.get("stores") or []
    if not isinstance(items, list):
        items = []
    total = js.get("totalCount") or js.get("total")
    return items, total


def brief(lbl, st, js):
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{lbl:<34} [{st}] ERR {str(js['message'])[:180]}", flush=True)
        return []
    if not isinstance(js, dict):
        print(f"{lbl:<34} [{st}] {str(js)[:150]}", flush=True)
        return []
    items, total = extract(js)
    print(f"{lbl:<34} [{st}] ✅ items={len(items)} total={total} ключи={sorted(js.keys())[:7]}", flush=True)
    for it in items[:3]:
        if isinstance(it, dict):
            print("   ", json.dumps(it, ensure_ascii=False)[:330], flush=True)
    return items


def box(lat1, lon1, lat2, lon2, types=None, dt=None):
    f = {"geo": {"typeName": "box",
                 "leftTopPoint": {"latitude": lat1, "longitude": lon1},
                 "rightBottomPoint": {"latitude": lat2, "longitude": lon2}},
         "storeTypeListV2": types or TYPES}
    if dt:
        f["deliveryTypeList"] = dt
    return {"filters": f}


print("\n── 1. КРАСНОДАР, МАЛЫЙ BOX (контроль) ──", flush=True)
st, js = raw("POST", "/v1/stores-facade/search",
             body=box(45.0693, 38.9670, 45.0649, 38.9801))
brief("KRD малый box", st, js)
time.sleep(1.3)

print("\n── 2. МОСКВА СЕВЕР, ШИРОКИЙ BOX ──", flush=True)
st, js = raw("POST", "/v1/stores-facade/search",
             body=box(55.94, 37.45, 55.80, 37.72))
brief("MSK север широкий", st, js)
time.sleep(1.3)

print("\n── 3. МОСКВА СЕВЕР, МАЛЫЙ BOX (Отрадное) ──", flush=True)
st, js = raw("POST", "/v1/stores-facade/search",
             body=box(55.8853, 37.6015, 55.8807, 37.6085))
brief("MSK Отрадное малый", st, js)
time.sleep(1.3)

print("\n── 4. DETAIL + ПАГИНАЦИЯ (Москва север) ──", flush=True)
b = box(55.94, 37.45, 55.80, 37.72)
b["pagination"] = {"offset": 0, "size": 50}
b["sorting"] = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}
st, js = raw("POST", "/v1/stores-facade/search/detail", body=b)
items = brief("MSK detail", st, js)
time.sleep(1.3)

print("\n── 5. БЕЗ storeTypeListV2 ──", flush=True)
b = {"filters": {"geo": {"typeName": "box",
                          "leftTopPoint": {"latitude": 55.94, "longitude": 37.45},
                          "rightBottomPoint": {"latitude": 55.80, "longitude": 37.72}}}}
st, js = raw("POST", "/v1/stores-facade/search", body=b)
brief("MSK без типов", st, js)
time.sleep(1.3)

print("\n── 6. ВСЯ МОСКВА ──", flush=True)
st, js = raw("POST", "/v1/stores-facade/search",
             body=box(56.02, 37.30, 55.55, 37.95))
brief("MSK вся", st, js)
time.sleep(1.3)

print("\n── 7. deliveryTypeList ──", flush=True)
for dt in [["DELIVERY_TYPE_OFFLINE"], ["DELIVERY_TYPE_PICKUP"], ["DELIVERY_TYPE_DELIVERY"]]:
    st, js = raw("POST", "/v1/stores-facade/search",
                 body=box(56.02, 37.30, 55.55, 37.95, dt=dt))
    brief(f"MSK {dt[0][14:]}", st, js)
    time.sleep(1.2)

print("\n" + "=" * 56, flush=True)
print("ищем: items>0 / totalCount>0 и адреса магазинов", flush=True)
