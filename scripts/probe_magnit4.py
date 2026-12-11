# scripts/probe_magnit4.py v1.0 — максимум limit, offset, каталог v2/search
import sys, time, collections
sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== MAGNIT: LIMIT/OFFSET + КАТАЛОГ v1.0 ===", flush=True)
codes = list(m.grid_codes(45.0355, 38.9753, step=0.03, max_points=4))
print("КОДЫ:", codes, flush=True)
if not codes:
    raise SystemExit("❌ кодов нет")
C0 = codes[0]
V1 = {"catalogType": "1",
      "stores": [{"storeCode": c, "storeType": "1"} for c in codes],
      "term": "хлеб"}


def call(path, body):
    st, js = m._request("POST", path, body=body)
    time.sleep(1.3)
    return st, js


def brief(label, st, js, n=200):
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{label:<28} [{st}] ERR {str(js['message'])[:n]}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{label:<28} [{st}] {str(js)[:100]}", flush=True)
        return None
    items = []
    for blk in js.get("stores") or []:
        if isinstance(blk, dict):
            items += [i for i in (blk.get("items") or []) if isinstance(i, dict)]
    if not items:
        for k in ("items", "goods", "products"):
            v = js.get(k)
            if isinstance(v, list):
                items += [i for i in v if isinstance(i, dict)]
    dist = dict(collections.Counter(i.get("storeCode") for i in items))
    disc = sum(1 for i in items if (i.get("promotion") or {}).get("discountPercent"))
    pl = [str(i.get("productId") or i.get("id")) for i in items]
    print(f"{label:<28} [{st}] items={len(items):<4} total={js.get('total')} disc={disc} {dist}", flush=True)
    if items:
        print(f"   первый={pl[0] if pl else '?'} последний={pl[-1] if pl else '?'} ключи={sorted(js.keys())[:9]}", flush=True)
    return items


print("\n── 1. МАКСИМУМ limit ──", flush=True)
best = 50
for n in [60, 70, 80, 90]:
    b = dict(V1); b["limit"] = n
    st, js = call("/v1/goods/multisearch", b)
    it = brief(f"limit={n}", st, js)
    if it:
        best = n
print(f"МАКС limit = {best}", flush=True)

print("\n── 2. OFFSET (плоско) ──", flush=True)
b = dict(V1); b["limit"] = 20
st, js = call("/v1/goods/multisearch", b)
base = brief("limit=20 offset=0", st, js)
b2 = dict(V1); b2["limit"] = 20; b2["offset"] = 20
st, js = call("/v1/goods/multisearch", b2)
off = brief("limit=20 offset=20", st, js)
if base and off:
    s1 = {str(i.get("productId") or i.get("id")) for i in base}
    s2 = {str(i.get("productId") or i.get("id")) for i in off}
    print(f"   новых при offset: {len(s2 - s1)} из {len(s2)}", flush=True)

print("\n── 3. V2/SEARCH: sort + storeCode ──", flush=True)
for typ, order in [("price", "asc"), ("popularity", "desc"), ("rating", "desc"),
                   ("discount", "desc"), ("default", "desc")]:
    b = {"pagination": {"limit": 50, "offset": 0},
         "sort": {"type": typ, "order": order},
         "storeCode": C0, "catalogType": "1", "storeType": "1",
         "term": "хлеб", "includeAdultGoods": True}
    st, js = call("/v2/goods/search", b)
    brief(f"sort={typ}/{order}", st, js, 160)

print("\n── 4. V2/SEARCH без term (весь каталог) ──", flush=True)
b = {"pagination": {"limit": 50, "offset": 0},
     "sort": {"type": "price", "order": "asc"},
     "storeCode": C0, "catalogType": "1", "storeType": "1",
     "includeAdultGoods": True,
     "filters": [{"id": "only_discount", "value": "true", "isEnabled": True}]}
st, js = call("/v2/goods/search", b)
brief("каталог+only_discount", st, js, 220)

print("\n" + "=" * 52, flush=True)
print(f"итог: макс limit={best}", flush=True)
