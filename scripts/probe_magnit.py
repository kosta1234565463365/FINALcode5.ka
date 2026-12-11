# scripts/probe_magnit.py v17.0 — порог агрегации + полный обход Москвы сеткой
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
import zlib

sys.path.insert(0, "/opt/5ka_bot")

print("=== ПОЛНЫЙ ОБХОД ГОРОДА v17.0 ===", flush=True)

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


def raw(path, body):
    data = json.dumps(body, ensure_ascii=False).encode()
    hd = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip, deflate",
          "Accept-Language": "ru-RU,ru;q=0.9", "Content-Type": "application/json",
          "Origin": "https://magnit.ru", "Referer": "https://magnit.ru/shops",
          "x-app-version": "2026.12.11-17.15", "x-client-name": "magnit",
          "x-device-id": DEV, "x-device-platform": "Web", "x-device-tag": "disabled",
          "x-magnit-bff": "1", "x-platform-version": "Windows Firefox 158"}
    try:
        req = urllib.request.Request(BASE + path, data=data, headers=hd, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            b = unpack(r.read(), r.headers.get("Content-Encoding"))
            try:
                return r.status, json.loads(b.decode("utf-8", "ignore"))
            except Exception:
                return r.status, {}
    except urllib.error.HTTPError as e:
        b = unpack(e.read(), e.headers.get("Content-Encoding") if e.headers else None)
        try:
            return e.code, json.loads(b.decode("utf-8", "ignore"))
        except Exception:
            return e.code, {}
    except Exception:
        return 0, {}


def boxbody(lat1, lon1, lat2, lon2, dt=None):
    f = {"geo": {"typeName": "box",
                 "leftTopPoint": {"latitude": lat1, "longitude": lon1},
                 "rightBottomPoint": {"latitude": lat2, "longitude": lon2}},
         "storeTypeListV2": TYPES}
    if dt:
        f["deliveryTypeList"] = dt
    return {"filters": f}


def stores_of(js):
    if not isinstance(js, dict):
        return [], True
    items = js.get("items")
    if isinstance(items, dict):
        items = items.get("items") or []
    if not isinstance(items, list):
        items = []
    real = [i for i in items if isinstance(i, dict) and i.get("externalId")]
    clusters = [i for i in items if isinstance(i, dict) and not i.get("externalId")]
    return real, bool(clusters)


print("\n── 1. ПОРОГ АГРЕГАЦИИ (Москва север) ──", flush=True)
for span in [0.05, 0.10, 0.14, 0.20, 0.30]:
    b = boxbody(55.87 + span / 2, 37.60 - span, 55.87 - span / 2, 37.60 + span)
    st, js = raw("/v1/stores-facade/search", b)
    real, has_cl = stores_of(js)
    print(f"  span={span:.2f}° → магазинов={len(real):<4} кластеры={'ДА' if has_cl else 'нет'}", flush=True)
    time.sleep(1.2)

print("\n── 2. ПАГИНАЦИЯ detail ──", flush=True)
seen = set()
for off in [0, 50, 100, 150]:
    b = boxbody(55.94, 37.45, 55.80, 37.72)
    b["pagination"] = {"offset": off, "size": 50}
    b["sorting"] = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}
    st, js = raw("/v1/stores-facade/search/detail", b)
    data = js.get("data") or [] if isinstance(js, dict) else []
    codes = [d["externalId"]["storeCode"] for d in data
             if isinstance(d, dict) and d.get("externalId")]
    new = len(set(codes) - seen)
    seen |= set(codes)
    print(f"  offset={off:<4} items={len(data):<3} новых={new:<3} всего={len(seen)} "
          f"totalCount={js.get('totalCount') if isinstance(js, dict) else '?'}", flush=True)
    time.sleep(1.2)

print("\n── 3. ПОЛНЫЙ ОБХОД МОСКВЫ СЕТКОЙ 0.10° ──", flush=True)
LAT_MIN, LAT_MAX = 55.55, 56.02
LON_MIN, LON_MAX = 37.30, 37.95
STEP = 0.10
found = {}
cells = 0
la = LAT_MIN
t0 = time.time()
while la < LAT_MAX:
    lo = LON_MIN
    while lo < LON_MAX:
        cells += 1
        b = boxbody(min(la + STEP, LAT_MAX), lo, la, min(lo + STEP * 1.6, LON_MAX))
        b["pagination"] = {"offset": 0, "size": 50}
        b["sorting"] = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}
        st, js = raw("/v1/stores-facade/search/detail", b)
        data = js.get("data") or [] if isinstance(js, dict) else []
        tot = js.get("totalCount") or 0 if isinstance(js, dict) else 0
        new = 0
        for d in data:
            if not isinstance(d, dict) or not d.get("externalId"):
                continue
            ex = d["externalId"]
            if ex.get("owner") != "OWNER_MAGNIT":
                continue
            c = ex.get("storeCode")
            if c and c not in found:
                found[c] = d
                new += 1
        print(f"  [{cells}] {la:.2f},{lo:.2f} total={tot:<4} новых={new:<3} всего={len(found)}", flush=True)
        # добираем страницы если total > 50
        off = 50
        while tot and off < tot and off < 400:
            b["pagination"] = {"offset": off, "size": 50}
            st, js = raw("/v1/stores-facade/search/detail", b)
            data = js.get("data") or [] if isinstance(js, dict) else []
            for d in data:
                if isinstance(d, dict) and d.get("externalId"):
                    ex = d["externalId"]
                    if ex.get("owner") == "OWNER_MAGNIT":
                        c = ex.get("storeCode")
                        if c and c not in found:
                            found[c] = d
            off += 50
            time.sleep(1.1)
        lo += STEP * 1.6
        time.sleep(1.1)
    la += STEP

print(f"\nклеток: {cells} | уникальных магазинов Магнита: {len(found)} | "
      f"время: {int(time.time()-t0)}с", flush=True)

types = {}
cities = {}
for d in found.values():
    t = d.get("storeTypeV2") or "?"
    types[t] = types.get(t, 0) + 1
print("по типам:", types, flush=True)
print("\nпервые 8:", flush=True)
for c, d in list(found.items())[:8]:
    print(f"  {c} | {d.get('storeTypeV2')} | {str(d.get('address'))[:58]}", flush=True)

json.dump(found, open("/tmp/msk_magnit.json", "w"), ensure_ascii=False)
print(f"\n✅ сохранено в /tmp/msk_magnit.json", flush=True)
