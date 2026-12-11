# scripts/probe_magnit.py v4.0 — парсим акционный каталог Магнита (SSR)
import json, re, gzip, time, urllib.request, urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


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


def resolve(data, i, depth=0):
    if depth > 6 or not isinstance(i, int):
        return i if not isinstance(i, int) else None
    if i < 0 or i >= len(data):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: resolve(data, x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [resolve(data, x, depth + 1) for x in v[:4]]
    return v


def num(x):
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, dict):
        for k in ("current", "value", "price", "amount"):
            if isinstance(x.get(k), (int, float)):
                return float(x[k])
    return None


URLS = [
    "https://magnit.ru/promo-catalog/28-sneki-orehi",
    "https://magnit.ru/promo-catalog/25-myaso-ptitsa-kolbasyi",
]

print("=== МАГНИТ: АКЦИОННЫЙ КАТАЛОГ v4.0 ===", flush=True)
allp = []

for url in URLS:
    print("\n── " + url.split("/")[-1] + " ──", flush=True)
    try:
        st, html, dt = get(url)
        print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {dt:.1f}s | {len(html)} симв", flush=True)
    except Exception as e:
        print("[FAIL] не скачалось:", str(e)[:120], flush=True)
        continue
    data = payload(html)
    if not data:
        print("[FAIL] payload не найден", flush=True)
        continue
    print(f"[OK ] payload: {len(data)} элементов", flush=True)

    seen, prods = set(), []
    for i, v in enumerate(data):
        if isinstance(v, dict) and "id" in v and "title" in v and "price" in v:
            p = resolve(data, i)
            key = str(p.get("id"))
            if key and key not in seen and len(key) >= 6:
                seen.add(key)
                prods.append(p)
    print(f"[OK ] товаров: {len(prods)}", flush=True)

    tc = [v for v in data if isinstance(v, dict) and "totalCount" in v]
    if tc:
        print("   totalCount:", [resolve(data, data.index(t)).get("totalCount") for t in tc[:2]], flush=True)

    rows = []
    for p in prods:
        pr = num(p.get("price"))
        old = num(p.get("oldPrice"))
        if pr is None:
            continue
        pct = round((1 - pr / old) * 100) if old and old > pr else 0
        rows.append((pct, pr, old, p.get("quantity"), str(p.get("title"))[:52], str(p.get("id"))))
    rows.sort(reverse=True)
    for pct, pr, old, q, name, plu in rows[:6]:
        print(f"   −{pct:>3}% | {pr} (было {old}) | ост={q} | {plu} | {name}", flush=True)
    deep = [r for r in rows if r[0] >= 40]
    print(f"   ✅ со скидкой ≥40%: {len(deep)} из {len(rows)}", flush=True)
    allp += rows
    time.sleep(2.5)

print("\n" + "=" * 50, flush=True)
if allp:
    print("✅✅ АКЦИОННЫЙ КАТАЛОГ МАГНИТА ПАРСИТСЯ БЕЗ БРАУЗЕРА", flush=True)
    print(f"✅ всего товаров: {len(allp)}", flush=True)
    print(f"✅ из них ≥40%: {len([r for r in allp if r[0] >= 40])}", flush=True)
    print("✅ остаток (quantity) есть" if any(r[3] for r in allp) else "⚠️ quantity пустой", flush=True)
    mx = max(r[1] for r in allp)
    print("ℹ️ цены В КОПЕЙКАХ (делим на 100)" if mx > 2000 else "ℹ️ цены в рублях", flush=True)
else:
    print("❌ товары не распознаны — пришли вывод целиком", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump(allp[:60], f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
