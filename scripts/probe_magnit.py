# scripts/probe_magnit.py v8.0 — каталог со скидками + пагинация Магнита
import sys, time, json
sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== MAGNIT: КАТАЛОГ СО СКИДКАМИ v8.0 ===", flush=True)
codes = list(m.grid_codes(45.0355, 38.9753, step=0.03, max_points=4))
print("КОДЫ:", codes, flush=True)
if not codes:
    raise SystemExit("❌ кодов нет")
C0 = codes[0]
ONLY = [{"id": "only_discount", "value": "true", "isEnabled": True}]


def body(limit=50, offset=0, sort="discount", order="desc", code=None, disc=True):
    b = {"pagination": {"limit": limit, "offset": offset},
         "sort": {"type": sort, "order": order},
         "storeCode": code or C0, "catalogType": "1", "storeType": "1",
         "includeAdultGoods": True}
    if disc:
        b["filters"] = ONLY
    return b


def call(b):
    st, js = m._request("POST", "/v2/goods/search", body=b)
    time.sleep(1.4)
    return st, js


def items_of(js):
    if not isinstance(js, dict):
        return []
    return [i for i in (js.get("items") or []) if isinstance(i, dict)]


def pct(i):
    return (i.get("promotion") or {}).get("discountPercent") or 0


def money(v):
    return round(v / 100, 2) if isinstance(v, (int, float)) else None


print("\n── 1. СТРУКТУРА ОТВЕТА ──", flush=True)
st, js = call(body())
if not isinstance(js, dict) or "message" in js:
    print("ERR", str(js)[:300], flush=True)
    raise SystemExit(1)
print("pagination:", json.dumps(js.get("pagination"), ensure_ascii=False), flush=True)
print("category:", json.dumps(js.get("category"), ensure_ascii=False)[:180], flush=True)
print("fastCategories:", json.dumps(js.get("fastCategories"), ensure_ascii=False)[:230], flush=True)
it = items_of(js)
print(f"items={len(it)} со скидкой={sum(1 for x in it if pct(x))}", flush=True)

print("\n── 2. МАКСИМУМ limit ──", flush=True)
best = 50
for n in [100, 200]:
    st, j = call(body(limit=n))
    if isinstance(j, dict) and "message" in j:
        print(f"limit={n}: ERR {str(j['message'])[:120]}", flush=True)
    else:
        print(f"limit={n}: items={len(items_of(j))}", flush=True)
        best = n

print("\n── 3. ПАГИНАЦИЯ offset ──", flush=True)
seen, pages = set(), []
for off in [0, 50, 100, 150]:
    st, j = call(body(limit=50, offset=off))
    ii = items_of(j)
    ids = {str(x.get("productId") or x.get("id")) for x in ii}
    new = len(ids - seen)
    seen |= ids
    pages.append((off, len(ii), new))
    print(f"offset={off:<4} items={len(ii):<4} новых={new:<4} всего={len(seen)}", flush=True)

print("\n── 4. ТОП СКИДОК ──", flush=True)
st, j = call(body(limit=50, sort="discount", order="desc"))
ii = sorted(items_of(j), key=pct, reverse=True)
for x in ii[:12]:
    ol = (x.get("promotion") or {}).get("oldPrice")
    print(f"  -{pct(x):>3}% | {money(x.get('price'))}₽ было {money(ol)}₽ | "
          f"ост={x.get('quantity')} | {x.get('productId')} | {str(x.get('name'))[:42]}", flush=True)
deep = [x for x in ii if pct(x) >= 40]
vdeep = [x for x in ii if pct(x) >= 70]
print(f"  >=40%: {len(deep)} | >=70%: {len(vdeep)} из {len(ii)}", flush=True)

print("\n── 5. ВТОРОЙ МАГАЗИН ──", flush=True)
if len(codes) > 1:
    st, j = call(body(limit=50, code=codes[1]))
    ii2 = items_of(j)
    print(f"  {codes[1]}: items={len(ii2)} >=40%={len([x for x in ii2 if pct(x) >= 40])}", flush=True)
    for x in sorted(ii2, key=pct, reverse=True)[:4]:
        print(f"  -{pct(x)}% | ост={x.get('quantity')} | {str(x.get('name'))[:44]}", flush=True)

print("\n── 6. КАТЕГОРИИ (для фильтра еды) ──", flush=True)
st, j = call(body(limit=50, disc=False))
fc = j.get("fastCategories") if isinstance(j, dict) else None
if fc:
    print(json.dumps(fc, ensure_ascii=False)[:600], flush=True)
oc = j.get("offerCategoryIds") if isinstance(j, dict) else None
print("offerCategoryIds:", json.dumps(oc, ensure_ascii=False)[:200], flush=True)

print("\n" + "=" * 52, flush=True)
print(f"✅ каталог со скидками | макс limit={best}", flush=True)
print(f"✅ уникальных с 4 страниц: {len(seen)}", flush=True)
print("✅ пагинация работает" if any(n > 0 for _, _, n in pages[1:]) else "⚠️ offset не даёт нового", flush=True)
print(f"✅ глубоких скидок >=40%: {len(deep)}", flush=True)
