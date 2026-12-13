# scripts/probe_magnit.py v20.0 — categoryIDs + полная карта API по export-псевдонимам
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== categoryIDs + КАРТА API v20.0 ===", flush=True)
CODE = "303857"
FOOD = 63963   # Молочный прилавок

print("\n── 1. КАРТА API: export → путь ──", flush=True)
api_files = [f for f in glob.glob("/tmp/j_*.js") + glob.glob("/tmp/jsreg/*")
             if "stores-facade/search" in open(f, encoding="utf-8", errors="ignore").read()]
print("API-чанки:", [os.path.basename(f) for f in api_files], flush=True)
api_map = {}
for f in api_files[:1]:
    s = open(f, encoding="utf-8", errors="ignore").read()
    pairs = []
    for mt in re.finditer(r"export\s*\{([^}]{20,6000})\}", s):
        for a, b in re.findall(r"([A-Za-z_$][\w$]*)\s+as\s+([A-Za-z_$][\w$]*)", mt.group(1)):
            pairs.append((a, b))
    print(f"export-пар: {len(pairs)}", flush=True)
    for local, alias in pairs:
        d = re.search(r"(?<![\w$])" + re.escape(local) + r"\s*=\s*\(", s)
        if not d:
            continue
        tail = s[d.end():d.end() + 320]
        p = re.search(r"`(/[^`]{2,90})`", tail)
        if p:
            api_map[alias] = p.group(1)
for alias in sorted(api_map):
    print(f"   {alias:<5} → {api_map[alias]}", flush=True)
print(f"путей раскрыто: {len(api_map)}", flush=True)
print("\nинтересные (акции/подборки/категории):", flush=True)
for alias, p in sorted(api_map.items()):
    if any(w in p.lower() for w in ("promo", "selection", "categor", "shelf", "goods")):
        print(f"   {alias:<5} → {p}", flush=True)


def post(path, body):
    st, js = m._request("POST", path, body=body)
    m._pause()
    return st, js


def show(lbl, st, js):
    if not isinstance(js, dict):
        print(f"{lbl:<42} [{st}] {str(js)[:110]}", flush=True)
        return None
    if "message" in js and "code" in js:
        print(f"{lbl:<42} [{st}] ERR {str(js['message'])[:110]}", flush=True)
        return None
    pg = js.get("pagination") or {}
    items = js.get("items") or []
    names = [i.get("name", "")[:30] for i in items[:3] if isinstance(i, dict)]
    print(f"{lbl:<42} [{st}] total={pg.get('totalCount')} items={len(items)} {names}", flush=True)
    return js


base = {"pagination": {"limit": 20, "offset": 0},
        "sort": {"type": "discount", "order": "desc"},
        "storeCode": CODE, "catalogType": "1", "storeType": "1",
        "includeAdultGoods": True,
        "filters": [{"id": "only_discount", "value": "true", "isEnabled": True}]}

print("\n── 2. categoryIDs В КАТАЛОГЕ ──", flush=True)
for lbl, extra in [
    ("categoryIDs [int]", {"categoryIDs": [FOOD]}),
    ("categoryIDs int", {"categoryIDs": FOOD}),
    ("categoryIDs [str]", {"categoryIDs": [str(FOOD)]}),
    ("categoryIDs + listingType", {"categoryIDs": [FOOD], "listingType": "goods"}),
    ("categoryId str", {"categoryId": str(FOOD)}),
    ("filter categoryIDs", {"filters": base["filters"] + [
        {"id": "categoryIDs", "value": str(FOOD), "isEnabled": True}]}),
]:
    b = json.loads(json.dumps(base))
    b.update(extra)
    st, js = post("/v2/goods/search", b)
    show(lbl, st, js)

print("\n── 3. categoryIDs В ФИЛЬТРАХ (проверка имени) ──", flush=True)
for lbl, extra in [
    ("без категории", {}),
    ("categoryIDs [int]", {"categoryIDs": [FOOD]}),
    ("categoryIds [int]", {"categoryIds": [FOOD]}),
]:
    b = {"storeCodes": [CODE], "catalogType": "1", "storeType": "1"}
    b.update(extra)
    st, js = post("/v1/goods/filters", b)
    tot = (js.get("pagination") or {}).get("totalCount") if isinstance(js, dict) else None
    groups = [g.get("id") for g in (js.get("filters") or [])] if isinstance(js, dict) else []
    print(f"{lbl:<42} [{st}] total={tot} группы={groups}", flush=True)

print("\n── 4. productTypes КАК ФИЛЬТР ЕДЫ ──", flush=True)
for val in ["Молоко", "Сыр", "Хлеб"]:
    b = json.loads(json.dumps(base))
    b["filters"].append({"id": "productTypes", "value": val, "isEnabled": True})
    st, js = post("/v2/goods/search", b)
    show(f"productTypes={val}", st, js)

print("\n" + "=" * 56, flush=True)
print("ищем: total упал с 1517 и в названиях только молочка", flush=True)
