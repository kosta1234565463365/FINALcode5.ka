# scripts/probe_magnit.py v8.0 — полный товар + справочник магазинов
import json, re, gzip, urllib.request
from collections import Counter

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
URL = ("https://magnit.ru/promo-product/2191228-steik-iz-svinoi-shei-v-marinade-"
       "gretskii-orekh-polufabrikat-1-kg?shopCode=992301")


def get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Encoding": "gzip",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ru-RU,ru;q=0.9"})
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return r.status, raw.decode("utf-8", "ignore")


def payload(html):
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    best = None
    for mm in re.finditer(r'>\s*(\[.{5000,}?\])\s*<', html, re.S):
        try:
            c = json.loads(mm.group(1))
            if isinstance(c, list) and (best is None or len(c) > len(best)):
                best = c
        except Exception:
            continue
    return best


def deref(data, i, d=0):
    if d > 4:
        return "..."
    if not isinstance(i, int):
        return i
    if i < 0 or i >= len(data):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: deref(data, x, d + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [deref(data, x, d + 1) for x in v[:4]]
    return v


def clean(o):
    if isinstance(o, dict):
        return {k: ("<img>" if k in ("image", "images") else clean(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [clean(x) for x in o[:4]]
    if isinstance(o, str) and len(o) > 90:
        return o[:90] + "…"
    return o


def j(o, n=700):
    try:
        return json.dumps(clean(o), ensure_ascii=False)[:n]
    except Exception:
        return str(o)[:n]


print("=== МАГНИТ: ТОВАР + МАГАЗИНЫ v8.0 ===", flush=True)
st, html = get(URL)
print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {len(html)} симв", flush=True)
data = payload(html)
if not data:
    print("[FAIL] payload", flush=True)
    raise SystemExit(1)
print(f"[OK ] payload: {len(data)}", flush=True)

print("\n── 1. ТОВАРЫ С ОСТАТКОМ (полностью) ──", flush=True)
prods = [i for i, v in enumerate(data)
         if isinstance(v, dict) and "quantity" in v and "price" in v]
print(f"найдено: {len(prods)}", flush=True)
for i in prods[:3]:
    print(f"\n[{i}] {j(deref(data, i), 900)}", flush=True)

print("\n── 2. МАГАЗИНЫ С РАСПИСАНИЕМ ──", flush=True)
sched = {i for i, v in enumerate(data) if isinstance(v, dict) and "dailySchedule" in v}
parents = [i for i, v in enumerate(data) if isinstance(v, dict)
           and any(isinstance(x, int) and x in sched for x in v.values())]
print(f"расписаний: {len(sched)} | родителей: {len(parents)}", flush=True)
for i in parents[:3]:
    print(f"\n[{i}] {j(deref(data, i), 800)}", flush=True)

print("\n── 3. ОБЪЕКТЫ code,id,name (первые 6) ──", flush=True)
cin = [i for i, v in enumerate(data)
       if isinstance(v, dict) and set(v.keys()) == {"code", "id", "name"}]
print(f"всего: {len(cin)}", flush=True)
for i in cin[:6]:
    print(f"  [{i}] {j(deref(data, i), 200)}", flush=True)
print("  … последние 3:", flush=True)
for i in cin[-3:]:
    print(f"  [{i}] {j(deref(data, i), 200)}", flush=True)

print("\n── 4. ОБЪЕКТЫ С АДРЕСОМ/КООРДИНАТАМИ ──", flush=True)
addr = []
for i, v in enumerate(data):
    if not isinstance(v, dict):
        continue
    ks = " ".join(v.keys()).lower()
    if any(x in ks for x in ("address", "addr", "city", "coord", "lat", "lon", "phone")):
        addr.append(i)
print(f"найдено: {len(addr)}", flush=True)
for i in addr[:5]:
    print(f"  [{i}] {j(deref(data, i), 500)}", flush=True)

print("\n── 5. КЛЮЧИ СО shop/store В СОСТОЯНИИ ──", flush=True)
keys = sorted({k for v in data if isinstance(v, dict) for k in v
               if re.search(r"(shop|store)", k, re.I)})
print(" ", keys[:30], flush=True)

print("\n── 6. СТРОКИ-АДРЕСА (любые) ──", flush=True)
sad = sorted({v for v in data if isinstance(v, str) and 15 < len(v) < 120
              and re.search(r"(ул|улиц|просп|шоссе|д\.|дом|г\.|город)", v, re.I)
              and not v.startswith("http") and "/" not in v})
print(f"найдено: {len(sad)}", flush=True)
for a in sad[:8]:
    print("  ", a[:100], flush=True)

print("\n" + "=" * 46, flush=True)
print(f"✅ товаров с остатком: {len(prods)}" if prods else "❌ товаров нет", flush=True)
print(f"✅ магазинов с расписанием: {len(parents)}" if parents else "⚠️ магазинов не распознано", flush=True)
print(f"✅ адресных объектов: {len(addr)}" if addr else "⚠️ адресов нет", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"products": [clean(deref(data, i)) for i in prods[:8]],
               "stores": [clean(deref(data, i)) for i in parents[:15]],
               "code_id_name": [clean(deref(data, i)) for i in cin[:40]],
               "addr_objs": [clean(deref(data, i)) for i in addr[:15]]},
              f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
