# scripts/probe_magnit.py v21.0 — /v1/promotions с categoryId: фильтр еды
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== /v1/promotions + КАТЕГОРИИ v21.0 ===", flush=True)
CODE = "303857"
FOOD = 63963      # Молочный прилавок
BREAD = 65001     # Хлеб и выпечка

print("\n── 1. ОБЁРТКИ ЭНДПОИНТОВ (метод, body/query) ──", flush=True)
api = None
for f in glob.glob("/tmp/j_*.js") + glob.glob("/tmp/jsreg/*"):
    s = open(f, encoding="utf-8", errors="ignore").read()
    if "stores-facade/search" in s:
        api = (f, s)
        break
wrappers = {}
if api:
    f, s = api
    pairs = []
    for mt in re.finditer(r"export\s*\{([^}]{20,6000})\}", s):
        pairs += re.findall(r"([A-Za-z_$][\w$]*)\s+as\s+([A-Za-z_$][\w$]*)", mt.group(1))
    for local, alias in pairs:
        if alias not in ("st", "ut", "rr", "w", "lt", "dt", "nr", "Jn", "yn", "bn"):
            continue
        d = re.search(r"(?<![\w$])" + re.escape(local) + r"\s*=\s*\(", s)
        if not d:
            continue
        frag = s[d.start():d.start() + 300].replace("\n", " ")
        wrappers[alias] = frag
        print(f"  {alias:<4} {frag[:230]}", flush=True)


def req(method, path, body=None, query=None):
    st, js = m._request(method, path, body=body, query=query)
    m._pause()
    return st, js


def show(lbl, st, js):
    if not isinstance(js, dict):
        print(f"{lbl:<44} [{st}] {str(js)[:120]}", flush=True)
        return None
    if "message" in js and "code" in js:
        print(f"{lbl:<44} [{st}] ERR {str(js['message'])[:130]}", flush=True)
        return None
    pg = js.get("pagination") or {}
    items = js.get("items") or js.get("goods") or js.get("data") or []
    if isinstance(items, dict):
        items = items.get("items") or []
    names = [i.get("name", "")[:30] for i in items[:4] if isinstance(i, dict)]
    print(f"{lbl:<44} [{st}] total={pg.get('totalCount') or js.get('total')} "
          f"items={len(items)} ключи={sorted(js.keys())[:7]}", flush=True)
    if names:
        print(f"     {names}", flush=True)
    return js


ctx = {"catalogType": "1", "storeType": "1", "storeCode": CODE, "storeId": CODE,
       "storeOwner": "OWNER_MAGNIT", "deliveryType": "DELIVERY_TYPE_OFFLINE",
       "serviceType": "express", "listingType": "goods",
       "sortBy": "discount", "order": "desc"}

print("\n── 2. /v1/promotions ──", flush=True)
for lbl, method, body, query in [
    ("POST полный ctx", "POST", {**ctx, "categoryId": FOOD}, None),
    ("POST без categoryId", "POST", dict(ctx), None),
    ("POST минимум", "POST", {"storeCode": CODE, "categoryId": FOOD}, None),
    ("POST + pagination", "POST",
     {**ctx, "categoryId": FOOD, "pagination": {"limit": 20, "offset": 0}}, None),
    ("GET ctx", "GET", None, {**ctx, "categoryId": FOOD}),
]:
    st, js = req(method, "/v1/promotions", body, query)
    show(lbl, st, js)

print("\n── 3. /v2/promotions/categories ──", flush=True)
for lbl, method, body, query in [
    ("POST ctx", "POST", dict(ctx), None),
    ("POST storeCode", "POST", {"storeCode": CODE, "catalogType": "1", "storeType": "1"}, None),
    ("GET storeCode", "GET", None, {"storeCode": CODE, "catalogType": "1", "storeType": "1"}),
]:
    st, js = req(method, "/v2/promotions/categories", body, query)
    show(lbl, st, js)

print("\n── 4. /v2/shelves и /v1/tiles ──", flush=True)
for path in ("/v2/shelves", "/v1/tiles"):
    for lbl, body in [("ctx", dict(ctx)), ("categoryId", {**ctx, "categoryId": FOOD})]:
        st, js = req("POST", path, body)
        show(f"{path} {lbl}", st, js)

print("\n── 5. /v1/promotions/type ──", flush=True)
st, js = req("POST", "/v1/promotions/type", dict(ctx))
show("type ctx", st, js)

print("\n── 6. ЕДА vs НЕ-ЕДА (если promotions работает) ──", flush=True)
for lbl, cid in [("Молочный", FOOD), ("Хлеб", BREAD), ("Гигиена", 64893)]:
    st, js = req("POST", "/v1/promotions", {**ctx, "categoryId": cid})
    show(f"categoryId={lbl}", st, js)

print("\n" + "=" * 56, flush=True)
print("ищем: items>0 у /v1/promotions и разный total у Молочный/Хлеб/Гигиена", flush=True)
