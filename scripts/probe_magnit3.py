# scripts/probe_magnit3.py v1.0 — limit v1 и каталог v2/search с пагинацией
import sys, time, collections
sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== MAGNIT: LIMIT + КАТАЛОГ v2 v1.0 ===", flush=True)
codes = list(m.grid_codes(45.0355, 38.9753, step=0.03, max_points=4))
print("КОДЫ:", codes, flush=True)
if not codes:
    raise SystemExit("❌ кодов нет")
C0 = codes[0]


def show(label, path, body, full=300):
    st, js = m._request("POST", path, body=body)
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{label:<30} [{st}] ERR {str(js['message'])[:full]}", flush=True)
        time.sleep(1.3)
        return None
    if not isinstance(js, dict):
        print(f"{label:<30} [{st}] {str(js)[:120]}", flush=True)
        time.sleep(1.3)
        return None
    items = []
    for blk in js.get("stores") or []:
        if isinstance(blk, dict):
            items += [i for i in (blk.get("items") or []) if isinstance(i, dict)]
    if not items:
        items = [i for i in (js.get("items") or js.get("goods") or []) if isinstance(i, dict)]
    dist = dict(collections.Counter(i.get("storeCode") for i in items))
    disc = sum(1 for i in items if (i.get("promotion") or {}).get("discountPercent"))
    print(f"{label:<30} [{st}] items={len(items):<4} total={js.get('total')} disc={disc} {dist}", flush=True)
    if items and len(items) > 31:
        print(f"   ключи: {sorted(js.keys())[:12]}", flush=True)
    time.sleep(1.3)
    return js


V1 = {"catalogType": "1",
      "stores": [{"storeCode": c, "storeType": "1"} for c in codes],
      "term": "хлеб"}

print("\n── 1. V1 LIMIT: ищем максимум ──", flush=True)
for n in [10, 20, 30, 50, 100]:
    b = dict(V1); b["limit"] = n
    show(f"limit={n}", "/v1/goods/multisearch", b)

print("\n── 2. V2/SEARCH: собираем по подсказкам ──", flush=True)
show("только pagination", "/v2/goods/search", {"pagination": {"limit": 50}})
show("+storeCodes", "/v2/goods/search",
     {"pagination": {"limit": 50}, "storeCodes": [C0], "catalogType": "1", "storeType": "1"})
show("+term", "/v2/goods/search",
     {"pagination": {"limit": 50}, "storeCodes": [C0], "catalogType": "1",
      "storeType": "1", "term": "хлеб"})
show("+onlyDiscount", "/v2/goods/search",
     {"pagination": {"limit": 50}, "storeCodes": [C0], "catalogType": "1",
      "storeType": "1", "onlyDiscount": True, "includeAdultGoods": True})
show("+filters", "/v2/goods/search",
     {"pagination": {"limit": 50}, "storeCodes": [C0], "catalogType": "1",
      "storeType": "1", "filters": [{"id": "only_discount", "value": "true", "isEnabled": True}]})

print("\n── 3. V2/MULTISEARCH: storeExternalIDs ──", flush=True)
show("externalIDs", "/v2/goods/multisearch",
     {"catalogType": "1", "term": "хлеб",
      "stores": [{"storeExternalIDs": [{"owner": "OWNER_MAGNIT", "storeCode": c}]} for c in codes]})
show("externalIDs плоско", "/v2/goods/multisearch",
     {"catalogType": "1", "term": "хлеб",
      "stores": [{"storeExternalIDs": {"owner": "OWNER_MAGNIT", "storeCode": C0}}]})

print("\n" + "=" * 52, flush=True)
print("ищем: limit который принят, и v2/search с items>31", flush=True)
