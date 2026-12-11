# scripts/probe_magnit.py v12.0 — категории с правильными типами, реестр с enum'ами
import glob
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

FILES = sorted(glob.glob("/tmp/j_*.js") + glob.glob("/tmp/jsreg/*"))
texts = {}
for f in FILES:
    try:
        texts[f] = open(f, encoding="utf-8", errors="ignore").read()
    except Exception:
        pass

print("=== КАТЕГОРИИ И РЕЕСТР v12.0 ===", flush=True)
print(f"чанков: {len(texts)}", flush=True)

CODE = "230999"
TYPES = [
    ("MM", "1", "express"),
    ("MM_MINI", "13", "express"),
    ("GM", "2", "dostavka"),
    ("DG", "3", "cosmetic"),
    ("ME", "6", "dostavka"),
    ("MC", "9", "express"),
    ("ZARYAD", "16", "express"),
]


def raw(method, path, body=None, query=None, extra=None):
    url = m.BASE + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    hd = m._headers()
    if extra:
        hd.update(extra)
    try:
        req = urllib.request.Request(url, data=data, headers=hd, method=method)
        with urllib.request.urlopen(req, timeout=25) as r:
            raw_b = r.read()
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw_b = gzip.decompress(raw_b)
            t = raw_b.decode("utf-8", "ignore")
            try:
                return r.status, json.loads(t)
            except Exception:
                return r.status, t
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            if (e.headers.get("Content-Encoding") or "").lower() == "gzip":
                b = gzip.decompress(b)
        except Exception:
            pass
        t = b.decode("utf-8", "ignore")
        try:
            return e.code, json.loads(t)
        except Exception:
            return e.code, t
    except Exception as e:
        return 0, str(e)[:150]


def brief(lbl, st, js, n=260):
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{lbl:<40} [{st}] ERR {str(js['message'])[:n]}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{lbl:<40} [{st}] {str(js)[:120]}", flush=True)
        return None
    items = [i for i in (js.get("items") or js.get("categories") or []) if isinstance(i, dict)]
    print(f"{lbl:<40} [{st}] items={len(items)} ключи={sorted(js.keys())[:9]}", flush=True)
    if items:
        print(f"   первый: {str(items[0])[:200]}", flush=True)
    return js


print("\n── 1. КАТЕГОРИИ С ПРАВИЛЬНЫМИ ТИПАМИ ──", flush=True)
for stype, cattype, svc in TYPES:
    q = {"storetype": stype, "catalogtype": cattype}
    st, js = raw("GET", f"/v3/categories/store/{CODE}", query=q)
    brief(f"{stype}/cat={cattype}/{svc}", st, js)
    time.sleep(1.2)


print("\n── 2. РЕЕСТР С ПОЛНЫМИ ЗАГОЛОВКАМИ ──", flush=True)
for stype, cattype, svc in TYPES[:4]:
    ex = {"x-delivery-type": "DELIVERY_TYPE_OFFLINE",
          "x-store-code": CODE,
          "x-service": svc}
    for body in [{"query": "Москва"},
                 {"cityFIASID": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5"},
                 {"circle": {"center": {"latitude": 55.88, "longitude": 37.6}, "radius": 10000}}]:
        st, js = raw("POST", "/v1/stores-facade/search", body=body, extra=ex)
        brief(f"{stype}/{svc}/{list(body)[0]}", st, js, 150)
        time.sleep(1.1)


print("\n── 3. РЕЕСТР С ТИПАМИ В ТЕЛЕ ──", flush=True)
for stype, cattype, svc in TYPES[:3]:
    for body in [{"query": "Москва", "storeTypes": [stype]},
                 {"cityFIASID": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5", "storeTypes": [stype]},
                 {"circle": {"center": {"latitude": 55.88, "longitude": 37.6}, "radius": 10000},
                  "deliveryType": "DELIVERY_TYPE_OFFLINE"}]:
        st, js = raw("POST", "/v1/stores-facade/search", body=body)
        brief(f"{stype}/{list(body.keys())}", st, js, 150)
        time.sleep(1.1)


print("\n── 4. ДРУГИЕ ЭНДПОИНТЫ ПРО МАГАЗИНЫ ──", flush=True)
for path in [f"/v1/stores-facade/search/detail",
             f"/v1/stores-facade/store",
             f"/customer_addresses/v1/address_book"]:
    st, js = raw("POST", path, body={"externalId": {"owner": "OWNER_MAGNIT", "storeCode": CODE}})
    brief(path.split("/")[-1], st, js)
    time.sleep(1.2)


print("\n" + "=" * 54, flush=True)
print("ищем: categories items>0, stores-facade 200", flush=True)
