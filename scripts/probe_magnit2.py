# scripts/probe_magnit2.py v1.0 — пагинация и фильтры multisearch Магнита
import sys, time, collections, json
sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== MAGNIT: ПАГИНАЦИЯ И ФИЛЬТРЫ v1.0 ===", flush=True)
codes = list(m.grid_codes(45.0355, 38.9753, step=0.03, max_points=4))
print("КОДЫ:", codes, flush=True)
if not codes:
    print("❌ кодов нет", flush=True)
    raise SystemExit(1)

BASE = {
    "catalogType": "1",
    "stores": [{"storeCode": c, "storeType": "1"} for c in codes],
    "term": "хлеб",
}


def run(label, path, extra, base=None):
    body = dict(base if base is not None else BASE)
    body.update(extra)
    st, js = m._request("POST", path, body=body)
    if not isinstance(js, dict):
        print(f"{label:<32} [{st}] {str(js)[:90]}", flush=True)
        time.sleep(1.4)
        return None
    if "code" in js and "message" in js:
        print(f"{label:<32} [{st}] ERR {str(js.get('message'))[:88]}", flush=True)
        time.sleep(1.4)
        return None
    items = []
    for blk in js.get("stores") or []:
        if isinstance(blk, dict):
            items += [i for i in (blk.get("items") or []) if isinstance(i, dict)]
    dist = dict(collections.Counter(i.get("storeCode") for i in items))
    disc = sum(1 for i in items if (i.get("promotion") or {}).get("discountPercent"))
    tots = js.get("total")
    print(f"{label:<32} [{st}] items={len(items):<4} total={tots} disc={disc} {dist}", flush=True)
    time.sleep(1.4)
    return js


print("\n── 1. БАЗА ──", flush=True)
run("baseline", "/v1/goods/multisearch", {})

print("\n── 2. ПАГИНАЦИЯ ──", flush=True)
for lbl, ex in [
    ("pagination.limit=100", {"pagination": {"limit": 100}}),
    ("pagination.limit+offset", {"pagination": {"limit": 100, "offset": 0}}),
    ("pagination.page/pageSize", {"pagination": {"page": 1, "pageSize": 100}}),
    ("pagination.number/size", {"pagination": {"number": 1, "size": 100}}),
    ("limit=100 (плоско)", {"limit": 100}),
    ("pageSize=100 (плоско)", {"pageSize": 100}),
]:
    run(lbl, "/v1/goods/multisearch", ex)

print("\n── 3. ТОЛЬКО СКИДКИ ──", flush=True)
run("onlyDiscount=true", "/v1/goods/multisearch", {"onlyDiscount": True})
run("filters[only_discount]", "/v1/goods/multisearch",
    {"filters": [{"id": "only_discount", "value": "true", "isEnabled": True}]})
run("onlyDiscount+limit", "/v1/goods/multisearch",
    {"onlyDiscount": True, "pagination": {"limit": 100}})

print("\n── 4. V2 ──", flush=True)
run("v2/multisearch", "/v2/goods/multisearch", {})
run("v2/search", "/v2/goods/search", {})
run("v2/multisearch+limit", "/v2/goods/multisearch", {"pagination": {"limit": 100}})

print("\n── 5. ШИРОКИЙ ЗАПРОС (одна буква) ──", flush=True)
run("term='а'", "/v1/goods/multisearch", {"term": "а"})
run("term='а'+limit100", "/v1/goods/multisearch", {"term": "а", "pagination": {"limit": 100}})

print("\n── 6. СОРТИРОВКА ПО СКИДКЕ ──", flush=True)
for sv in ["salePercent", "discount", "price"]:
    run(f"sortBy={sv}", "/v1/goods/multisearch", {"sortBy": sv, "onlyDiscount": True})

print("\n" + "=" * 52, flush=True)
print("смотри: где items выросло относительно baseline", flush=True)
print("и где disc>0 при onlyDiscount — фильтр работает", flush=True)
