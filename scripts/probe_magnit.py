# scripts/probe_magnit.py v18.0 — фильтр еды: дерево категорий + фильтры каталога
import json
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== ФИЛЬТР ЕДЫ v18.0 ===", flush=True)
CODE = "303857"   # MM, 1517 акций


def brief(lbl, st, js, n=300):
    if isinstance(js, dict) and "message" in js and "code" in js:
        print(f"{lbl:<44} [{st}] ERR {str(js['message'])[:150]}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{lbl:<44} [{st}] {str(js)[:120]}", flush=True)
        return None
    items = js.get("items") or []
    pg = js.get("pagination") or {}
    print(f"{lbl:<44} [{st}] items={len(items)} total={pg.get('totalCount')} "
          f"ключи={sorted(js.keys())[:8]}", flush=True)
    if items:
        names = [i.get("name", "")[:32] for i in items[:4] if isinstance(i, dict)]
        print(f"     {names}", flush=True)
    return js


print("\n── 1. ДЕРЕВО КАТЕГОРИЙ MM ──", flush=True)
st, js = m._request("GET", f"/v3/categories/store/{CODE}",
                    query={"storetype": 1, "catalogtype": 1})
tree = js.get("items") or [] if isinstance(js, dict) else []
print(f"[{st}] корней: {len(tree)}", flush=True)
food_ids = []
for c in tree:
    if not isinstance(c, dict):
        continue
    nm = c.get("name")
    cid = c.get("id")
    kids = c.get("children") or []
    print(f"  {cid} | {nm} | детей={len(kids)} | seo={c.get('seoCode')}", flush=True)
    for k in kids[:6]:
        if isinstance(k, dict):
            print(f"      {k.get('id')} | {k.get('name')} | seo={k.get('seoCode')}", flush=True)
    if nm and any(w in nm.lower() for w in ("молоч", "хлеб", "мясо", "овощ", "продукт", "бакале")):
        food_ids.append((cid, nm))
print(f"\nкандидаты в еду: {food_ids}", flush=True)
time.sleep(1.3)

print("\n── 2. ЭНДПОИНТ ФИЛЬТРОВ ──", flush=True)
for body in [{"storeCodes": [CODE]},
             {"storeCodes": [CODE], "catalogType": "1", "storeType": "1"},
             {"stores": [{"storeCode": CODE, "storeType": "1"}], "catalogType": "1"}]:
    st, js = m._request("POST", "/v1/goods/filters", body=body)
    brief(f"filters {list(body.keys())}", st, js)
    if st == 200 and isinstance(js, dict):
        print("     ПОЛНО:", json.dumps(js, ensure_ascii=False)[:900], flush=True)
    time.sleep(1.3)

print("\n── 3. КАТЕГОРИЯ В ЗАПРОСЕ КАТАЛОГА ──", flush=True)
base = {"pagination": {"limit": 20, "offset": 0},
        "sort": {"type": "discount", "order": "desc"},
        "storeCode": CODE, "catalogType": "1", "storeType": "1",
        "includeAdultGoods": True}
cid = food_ids[0][0] if food_ids else (tree[0].get("id") if tree else None)
print(f"пробуем category id = {cid}", flush=True)
variants = [
    ("categoryId", {**base, "categoryId": cid}),
    ("offerCategoryIds", {**base, "offerCategoryIds": [cid]}),
    ("categoryIds", {**base, "categoryIds": [cid]}),
    ("filter category", {**base, "filters": [{"id": "category", "value": str(cid), "isEnabled": True}]}),
    ("filter category_id", {**base, "filters": [{"id": "category_id", "value": str(cid), "isEnabled": True}]}),
    ("filter categories", {**base, "filters": [{"id": "categories", "value": str(cid), "isEnabled": True}]}),
    ("category obj", {**base, "category": {"id": cid}}),
]
for lbl, b in variants:
    st, js = m._request("POST", "/v2/goods/search", body=b)
    brief(lbl, st, js)
    time.sleep(1.3)

print("\n── 4. ПОИСК ПО TERM vs КАТЕГОРИЯ ──", flush=True)
for term in ["молоко", "хлеб", "сыр"]:
    b = {**base, "term": term}
    st, js = m._request("POST", "/v2/goods/search", body=b)
    brief(f"term={term}", st, js)
    time.sleep(1.3)

print("\n" + "=" * 56, flush=True)
print("ищем: вариант, где total резко меньше 1517 и названия — еда", flush=True)
