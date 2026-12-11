# scripts/probe_magnit.py v11.0 — конфиг типов, заголовки, OFFLINE-режим, категории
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

print("=== OFFLINE-РЕЖИМ И РЕЕСТР v11.0 ===", flush=True)
print(f"чанков: {len(texts)}", flush=True)

print("\n── 1. КОНФИГ ТИПОВ (offlineCatalogType / service / owner) ──", flush=True)
for f, s in texts.items():
    if "offlineCatalogType" in s and "OWNER_MAGNIT" in s:
        i = s.find("offlineCatalogType")
        print(f"== {os.path.basename(f)}", flush=True)
        print(s[max(0, i - 1800):i + 1800].replace("\n", " "), flush=True)
        break

print("\n── 2. КАСТОМНЫЕ ЗАГОЛОВКИ x- ──", flush=True)
hdrs = {}
for f, s in texts.items():
    for h in re.findall(r"[`\"'](x-[a-z0-9\-]{2,40})[`\"']", s):
        hdrs.setdefault(h, os.path.basename(f))
for h in sorted(hdrs):
    print(f"   {h}   ← {hdrs[h]}", flush=True)

CODE = "230999"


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
        print(f"{lbl:<34} [{st}] ERR {str(js['message'])[:n]}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{lbl:<34} [{st}] {str(js)[:120]}", flush=True)
        return None
    items = []
    for blk in js.get("stores") or []:
        if isinstance(blk, dict):
            items += [i for i in (blk.get("items") or []) if isinstance(i, dict)]
    if not items:
        items = [i for i in (js.get("items") or js.get("categories") or []) if isinstance(i, dict)]
    print(f"{lbl:<34} [{st}] items={len(items)} ключи={sorted(js.keys())[:9]}", flush=True)
    return js


print("\n── 3. V2/MULTISEARCH С deliveryType ──", flush=True)
for dt in ["DELIVERY_TYPE_OFFLINE", "DELIVERY_TYPE_PICKUP", "DELIVERY_TYPE_DELIVERY"]:
    for stype in ["STORE_TYPE_MM", "STORE_TYPE_ME"]:
        b = {"term": "хлеб", "limit": 10, "deliveryType": dt,
             "stores": [{"storeType": stype,
                         "storeExternalIDs": [{"owner": "OWNER_MAGNIT", "storeCode": CODE}]}]}
        st, js = raw("POST", "/v2/goods/multisearch", body=b)
        brief(f"{dt[14:]}+{stype[11:]}", st, js)
        time.sleep(1.3)

print("\n── 4. КАТЕГОРИИ МАГАЗИНА ──", flush=True)
for q in [None, {"storetype": "STORE_TYPE_MM"}, {"storetype": "MM", "catalogtype": "1"}]:
    st, js = raw("GET", f"/v3/categories/store/{CODE}", query=q)
    brief(f"categories q={list(q) if q else 'нет'}", st, js)
    time.sleep(1.2)

print("\n── 5. РЕЕСТР С ЗАГОЛОВКАМИ РЕЖИМА ──", flush=True)
cands = [
    {"x-delivery-type": "DELIVERY_TYPE_OFFLINE"},
    {"x-delivery-type": "DELIVERY_TYPE_OFFLINE", "x-store-code": CODE},
    {"x-delivery-type": "DELIVERY_TYPE_OFFLINE", "x-store-code": CODE, "x-service": "core_mm"},
]
bodies = [
    {"query": "Москва"},
    {"cityFIASID": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5"},
    {"circle": {"center": {"latitude": 55.88, "longitude": 37.6}, "radius": 10000}},
]
for ex in cands:
    for b in bodies:
        st, js = raw("POST", "/v1/stores-facade/search", body=b, extra=ex)
        brief(f"{list(ex)[-1]}|{list(b)[0]}", st, js, 150)
        time.sleep(1.2)

print("\n" + "=" * 54, flush=True)
print("ищем: items>0 в multisearch OFFLINE, категории, 200 у реестра", flush=True)
