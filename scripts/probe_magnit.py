# scripts/probe_magnit.py v19.0 — точные id фильтров + категория через них
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== ID ФИЛЬТРОВ v19.0 ===", flush=True)
CODE = "303857"
FOOD = 63963   # Молочный прилавок


def post(path, body):
    st, js = m._request("POST", path, body=body)
    m._pause()
    return st, js


print("\n── 1. СТРУКТУРА /v1/goods/filters ──", flush=True)
st, js = post("/v1/goods/filters",
              {"storeCodes": [CODE], "catalogType": "1", "storeType": "1"})
print(f"[{st}] ключи: {sorted(js.keys()) if isinstance(js, dict) else js}", flush=True)
groups = js.get("filters") or [] if isinstance(js, dict) else []
print(f"групп фильтров: {len(groups)}", flush=True)
ids = []
for g in groups:
    if not isinstance(g, dict):
        continue
    els = g.get("elements") or []
    meta = {k: v for k, v in g.items() if k != "elements"}
    print(f"\n  ГРУППА {json.dumps(meta, ensure_ascii=False)[:300]}", flush=True)
    print(f"    элементов={len(els)} первые={json.dumps(els[:3], ensure_ascii=False)[:260]}", flush=True)
    for key in ("id", "code", "name", "type", "field"):
        if g.get(key):
            ids.append((key, g[key]))
print(f"\nresultId: {js.get('resultId') if isinstance(js, dict) else None}", flush=True)
print("собранные идентификаторы:", ids[:20], flush=True)

print("\n── 2. КАТЕГОРИЯ ЧЕРЕЗ НАЙДЕННЫЕ id ──", flush=True)
base = {"pagination": {"limit": 20, "offset": 0},
        "sort": {"type": "discount", "order": "desc"},
        "storeCode": CODE, "catalogType": "1", "storeType": "1",
        "includeAdultGoods": True,
        "filters": [{"id": "only_discount", "value": "true", "isEnabled": True}]}


def show(lbl, st, js):
    if not isinstance(js, dict):
        print(f"{lbl:<40} [{st}] {str(js)[:110]}", flush=True)
        return
    if "message" in js and "code" in js:
        print(f"{lbl:<40} [{st}] ERR {str(js['message'])[:110]}", flush=True)
        return
    pg = js.get("pagination") or {}
    items = js.get("items") or []
    names = [i.get("name", "")[:30] for i in items[:3] if isinstance(i, dict)]
    print(f"{lbl:<40} [{st}] total={pg.get('totalCount')} {names}", flush=True)


cands = set()
for k, v in ids:
    if isinstance(v, str) and any(w in v.lower() for w in ("categ", "катег", "cat")):
        cands.add(v)
cands |= {"category", "categoryId", "categoryIds", "offerCategoryIds", "categories", "cat"}
for cid in sorted(cands):
    b = json.loads(json.dumps(base))
    b["filters"].append({"id": cid, "value": str(FOOD), "isEnabled": True})
    st, js = post("/v2/goods/search", b)
    show(f"filter id={cid}", st, js)

print("\n── 3. КАТЕГОРИЯ КАК СПИСОК / seoCode ──", flush=True)
for lbl, extra in [
    ("offerCategoryIds list", {"offerCategoryIds": [FOOD]}),
    ("category seoCode", {"category": "testmmmolochnyy_prilavok"}),
    ("seoCode", {"seoCode": "testmmmolochnyy_prilavok"}),
    ("categorySeoCode", {"categorySeoCode": "testmmmolochnyy_prilavok"}),
    ("shelfId", {"shelfId": FOOD}),
    ("rubricId", {"rubricId": FOOD}),
]:
    b = json.loads(json.dumps(base))
    b.update(extra)
    st, js = post("/v2/goods/search", b)
    show(lbl, st, js)

print("\n── 4. КАК САЙТ СТРОИТ ЗАПРОС КАТАЛОГА (JS) ──", flush=True)
files = sorted(glob.glob("/tmp/j_*.js") + glob.glob("/tmp/jsreg/*"))
print(f"чанков: {len(files)}", flush=True)
shown = 0
for f in files:
    try:
        s = open(f, encoding="utf-8", errors="ignore").read()
    except Exception:
        continue
    for kw in ("offerCategoryIds", "categoryId:", "categoryIds"):
        for mt in re.finditer(re.escape(kw), s):
            a = max(0, mt.start() - 320)
            b = min(len(s), mt.end() + 380)
            frag = s[a:b].replace("\n", " ")
            if any(x in frag for x in ("props:", "emits:", "data-v-", "class:")):
                continue
            print(f"\n{kw} :: {os.path.basename(f)}", flush=True)
            print("   ", frag[:640], flush=True)
            shown += 1
            break
        if shown >= 8:
            break
    if shown >= 8:
        break
print(f"\nфрагментов: {shown}", flush=True)
print("=" * 56, flush=True)
print("ищем: total заметно меньше 1517 и только молочка в названиях", flush=True)
