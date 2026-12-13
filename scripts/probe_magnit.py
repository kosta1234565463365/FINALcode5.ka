# scripts/probe_magnit.py v22.0 — GET /v1/promotions с клиентскими заголовками
import json
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== GET /v1/promotions v22.0 ===", flush=True)
CODE = "303857"
FOOD = 63963
BREAD = 65001
HYG = 64893

HDR = {
    "X-App-Version": "2026.12.11-17.15",
    "X-Client-Name": "magnit",
    "X-Device-Id": "ad92c6a5-2ef5-4589-8d87-ae2f0cef3aa9",
    "X-Device-Platform": "Web",
    "X-Device-Tag": "disabled",
    "X-Platform-Version": "Windows Firefox 158",
}

CTX = {"catalogType": "1", "storeType": "1", "storeCode": CODE, "storeId": CODE,
       "storeOwner": "OWNER_MAGNIT", "deliveryType": "DELIVERY_TYPE_OFFLINE",
       "serviceType": "express", "listingType": "goods",
       "sortBy": "discount", "order": "desc"}


def get(path, query):
    st, js = m._request("GET", path, query=query, extra_headers=HDR)
    m._pause()
    return st, js


def show(lbl, st, js, dump=False):
    if not isinstance(js, dict):
        print(f"{lbl:<42} [{st}] {str(js)[:130]}", flush=True)
        return None
    if "message" in js and "code" in js:
        print(f"{lbl:<42} [{st}] ERR {str(js['message'])[:140]}", flush=True)
        return None
    pg = js.get("pagination") or {}
    items = js.get("items") or js.get("goods") or js.get("data") or js.get("promotions") or []
    if isinstance(items, dict):
        items = items.get("items") or []
    names = [i.get("name", "")[:30] for i in items[:4] if isinstance(i, dict)]
    print(f"{lbl:<42} [{st}] total={pg.get('totalCount') or js.get('total')} "
          f"items={len(items)} ключи={sorted(js.keys())[:8]}", flush=True)
    if names:
        print(f"     {names}", flush=True)
    if dump and items:
        print("     ПЕРВЫЙ:", json.dumps(items[0], ensure_ascii=False)[:600], flush=True)
    return js


print("\n── 1. /v1/promotions GET ──", flush=True)
for lbl, q in [
    ("полный ctx + categoryId", {**CTX, "categoryId": FOOD}),
    ("полный ctx без категории", dict(CTX)),
    ("storeCode + categoryId", {"storeCode": CODE, "categoryId": FOOD}),
    ("storeId + categoryId", {"storeId": CODE, "categoryId": FOOD}),
    ("ctx + limit/offset", {**CTX, "categoryId": FOOD, "limit": 20, "offset": 0}),
    ("только storeCode", {"storeCode": CODE}),
]:
    st, js = get("/v1/promotions", q)
    show(lbl, st, js, dump=True)

print("\n── 2. /v2/promotions/categories GET ──", flush=True)
for lbl, q in [
    ("ctx", dict(CTX)),
    ("storeCode+cat+type", {"storeCode": CODE, "catalogType": "1", "storeType": "1"}),
]:
    st, js = get("/v2/promotions/categories", q)
    show(lbl, st, js, dump=True)

print("\n── 3. /v1/promotions/type и /v1/tiles GET ──", flush=True)
for path in ("/v1/promotions/type", "/v1/tiles", "/v1/promotions/partner-products"):
    st, js = get(path, dict(CTX))
    show(path, st, js)

print("\n── 4. ЕДА vs НЕ-ЕДА ──", flush=True)
for lbl, cid in [("Молочный", FOOD), ("Хлеб", BREAD), ("Гигиена", HYG)]:
    st, js = get("/v1/promotions", {**CTX, "categoryId": cid})
    show(f"categoryId={lbl}", st, js)

print("\n── 5. /v1/selections/store (подборки) ──", flush=True)
st, js = get(f"/v1/selections/store/{CODE}", {"catalogType": "1", "storeType": "1"})
show("selections", st, js, dump=True)

print("\n" + "=" * 56, flush=True)
print("ищем: items>0 и РАЗНЫЙ total у Молочный/Хлеб/Гигиена", flush=True)
