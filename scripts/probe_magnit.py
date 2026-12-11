# scripts/probe_magnit.py v7.1 — остаток + справочник магазинов Магнита
import json, re, gzip, time, urllib.request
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
    if d > 5:
        return "..."
    if not isinstance(i, int):
        return i
    if i < 0 or i >= len(data):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: deref(data, x, d + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [deref(data, x, d + 1) for x in v[:6]]
    return v


def j(v, n=260):
    try:
        return json.dumps(v, ensure_ascii=False)[:n]
    except Exception:
        return str(v)[:n]


print("=== МАГНИТ: ОСТАТОК + МАГАЗИНЫ v7.1 ===", flush=True)
st, html = get(URL)
print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {len(html)} симв", flush=True)
data = payload(html)
if not data:
    print("[FAIL] payload не найден", flush=True)
    raise SystemExit(1)
print(f"[OK ] payload: {len(data)}", flush=True)

sigs = Counter()
for v in data:
    if isinstance(v, dict):
        sigs[tuple(sorted(v.keys()))] += 1
print(f"\n── СИГНАТУРЫ (топ-12 из {len(sigs)}) ──", flush=True)
for k, n in sigs.most_common(12):
    print(f"  {n:>4}x  {','.join(k)[:130]}", flush=True)

qs = [i for i, v in enumerate(data) if isinstance(v, dict) and "quantity" in v]
print(f"\n── 1. ОСТАТОК (quantity): {len(qs)} объектов ──", flush=True)
for i in qs[:4]:
    print(f"  [{i}] {j(deref(data, i), 300)}", flush=True)

stores = []
for i, v in enumerate(data):
    if not isinstance(v, dict):
        continue
    ks = {k.lower() for k in v}
    if ("storecode" in ks or "code" in ks) and (
            "address" in ks or "lat" in ks or "latitude" in ks or "city" in ks):
        stores.append((i, deref(data, i)))
print(f"\n── 2. МАГАЗИНЫ: {len(stores)} ──", flush=True)
for i, o in stores[:5]:
    print(f"  [{i}] {j(o, 280)}", flush=True)

codes = sorted({v for v in data if isinstance(v, str) and re.fullmatch(r"\d{6}", v)})
print(f"\n── 3. КОДОВ 6 ЦИФР: {len(codes)} ──", flush=True)
print(" ", codes[:30], flush=True)

addrs = sorted({v for v in data if isinstance(v, str) and len(v) > 12
                and re.search(r"(ул\.|улица|просп|ш\.|д\.)", v, re.I)})
print(f"\n── 4. АДРЕСОВ: {len(addrs)} ──", flush=True)
for a in addrs[:6]:
    print("  ", a[:100], flush=True)

lat = [v for v in data if isinstance(v, (int, float)) and 54 < v < 58]
lon = [v for v in data if isinstance(v, (int, float)) and 35 < v < 40]
print(f"\n── 5. КООРДИНАТЫ: широт {len(lat)} {lat[:4]} | долгот {len(lon)} {lon[:4]}", flush=True)

paths = sorted({v for v in data if isinstance(v, str) and v.startswith("/")
                and re.search(r"(api|goods|catalog|store|shop)", v, re.I)})
print(f"\n── 6. ПУТИ: {len(paths)} ──", flush=True)
for p in paths[:14]:
    print("  ", p[:100], flush=True)

hosts = sorted({v for v in data if isinstance(v, str) and v.startswith("http")})
print(f"\n── 7. ХОСТЫ: {len(hosts)} ──", flush=True)
for h in hosts[:10]:
    print("  ", h[:100], flush=True)

imgs = [v for v in data if isinstance(v, str) and "promo-images" in v]
print("\n── 8. PLU ИЗ КАРТИНКИ ──", flush=True)
for im in imgs[:3]:
    m = re.match(r"(\d{6,13})", im.rsplit("/", 1)[-1])
    print(f"  PLU={m.group(1) if m else 'НЕТ'} | {im[:70]}", flush=True)

print("\n" + "=" * 46, flush=True)
print("✅ остаток есть" if qs else "❌ остатка нет", flush=True)
print(f"✅ магазинов: {len(stores)}" if stores else "⚠️ магазины не распознаны", flush=True)
print(f"✅ кодов: {len(codes)}" if codes else "⚠️ кодов нет", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"qty": [deref(data, i) for i in qs[:6]],
               "stores": [o for _, o in stores[:20]],
               "codes": codes, "addrs": addrs[:30],
               "paths": paths[:40], "hosts": hosts[:30]}, f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
