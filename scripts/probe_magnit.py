# scripts/probe_magnit.py v7.0 — остаток + справочник магазинов Магнита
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
    t = time.time()
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return r.status, raw.decode("utf-8", "ignore"), time.time() - t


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


def deref(data, i, depth=0):
    if depth > 5:
        return "..."
    if not isinstance(i, int):
        return i
    if i < 0 or i >= len(data):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: deref(data, x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [deref(data, x, depth + 1) for x in v[:8]]
    return v


def j(v, n=200):
    try:
        return json.dumps(v, ensure_ascii=False)[:n]
    except Exception:
        return str(v)[:n]


def plu_of(img):
    if not isinstance(img, str):
        return ""
    frag = img.rsplit("/", 1)[-1]
    m = re.match(r"(\d{6,13})", frag)
    return m.group(1) if m else ""


print("=== МАГНИТ: ОСТАТОК + МАГАЗИНЫ v7.0 ===", flush=True)
st, html, dt = get(URL)
print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {dt:.1f}s | {len(html)} симв", flush=True)
data = payload(html)
if not data:
    print("[FAIL] payload не найден", flush=True)
    raise SystemExit(1)
print(f"[OK ] payload: {len(data)} элементов", flush=True)

sigs = Counter()
for v in data:
    if isinstance(v, dict):
        sigs[tuple(sorted(v.keys()))] += 1
print(f"\n── СИГНАТУРЫ (топ-14 из {len(sigs)}) ──", flush=True)
for keys, n in sigs.most_common(14):
    print(f"  {n:>4}x  {','.join(keys)[:150]}", flush=True)

print("\n── 1. ОБЪЕКТЫ С quantity (ОСТАТОК) ──", flush=True)
qs = [i for i, v in enumerate(data) if isinstance(v, dict) and "quantity" in v]
print(f"найдено: {len(qs)}", flush=True)
for i in qs[:4]:
    o = deref(data, i)
    print(f"  [{i}] {j(o, 320)}", flush=True)

print("\n── 2. МАГАЗИНЫ (код / адрес / координаты) ──", flush=True)
stores = []
for i, v in enumerate(data):
    if not isinstance(v, dict):
        continue
    ks = {k.lower() for k in v}
    if ("storecode" in ks or "code" in ks) and (
            "address" in ks or "lat" in ks or "latitude" in ks or "city" in ks):
        stores.append((i, deref(data, i)))
print(f"найдено: {len(stores)}", flush=True)
for i, o in stores[:6]:
    print(f"  [{i}] {j(o, 300)}", flush=True)

print("\n── 3. ВСЕ 6-ЗНАЧНЫЕ КОДЫ ──", flush=True)
codes = sorted({v for v in data if isinstance(v, str) and re.fullmatch(r"\d{6}", v)})
print(f"количество: {len(codes)}", flush=True)
print(" ", codes[:40], flush=True)

print("\n── 4. АДРЕСА ──", flush=True)
addrs = sorted({v for v in data if isinstance(v, str)
                and len(v) > 12 and re.search(r"(ул\.|улица|просп|ш\.|д\.|г\.)", v, re.I)})
print(f"найдено: {len(addrs)}", flush=True)
for a in addrs[:8]:
    print("  ", a[:110], flush=True)

print("\n── 5. КООРДИНАТЫ ──", flush=True)
coords = [v for v in data if isinstance(v, (int, float)) and 54 < v < 58]
lons = [v for v in data if isinstance(v, (int, float)) and 35 < v < 40]
print(f"широт: {len(coords)} {coords[:6]} | долгот: {len(lons)} {lons[:6]}", flush=True)

print("\n── 6. API-ПУТИ И ХОСТЫ ──", flush=True)
paths = sorted({v for v in data if isinstance(v, str) and v.startswith("/")
                and re.search(r"(api|goods|catalog|store|shop|promo)", v, re.I)})
for p in paths[:20]:
    print("  ", p[:110], flush=True)
hosts = sorted({v for v in data if isinstance(v, str) and v.startswith("http")})
for h in hosts[:14]:
    print("  H", h[:110], flush=True)

print("\n── 7. PLU ИЗ КАРТИНКИ ──", flush=True)
imgs = [v for v in data if isinstance(v, str) and "promo-images" in v]
for im in imgs[:3]:
    print(f"  PLU={plu_of(im) or 'НЕТ'} | {im[:80]}", flush=True)

print("\n" + "=" * 50, flush=True)
print("✅ остаток есть" if qs else "❌ остатка нет", flush=True)
print(f"✅ магазинов с кодом+адресом: {len(stores)}" if stores else "⚠️ магазины не распознаны", flush=True)
print(f"✅ кодов магазинов: {len(codes)}" if codes else "⚠️ кодов нет", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"quantity": [deref(data, i) for i in qs[:6]],
               "stores": [o for _, o in stores[:20]],
               "codes": codes, "addresses": addrs[:30],
               "paths": paths[:40], "hosts": hosts[:30]}, f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
