# scripts/probe_magnit.py v5.0 — диагностика структуры промо-каталога Магнита
import json, re, gzip, time, urllib.request, urllib.error
from collections import Counter

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
URL = "https://magnit.ru/promo-catalog/25-myaso-ptitsa-kolbasyi"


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


def load_payload(html):
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            return json.loads(m.group(1)), "__NUXT_DATA__"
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
    return best, "fallback"


print("=== МАГНИТ: СТРУКТУРА ПРОМО-КАТАЛОГА v5.0 ===", flush=True)
try:
    st, html, dt = get(URL)
    print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {dt:.1f}s | {len(html)} симв", flush=True)
except Exception as e:
    print("[FAIL] скачивание:", str(e)[:150], flush=True)
    raise SystemExit(1)

data, src = load_payload(html)
if not data:
    print("[FAIL] payload не найден", flush=True)
    raise SystemExit(1)
print(f"[OK ] payload: {len(data)} элементов (источник {src})", flush=True)

# 1. какие вообще есть объекты
sigs = Counter()
for v in data:
    if isinstance(v, dict):
        sigs[tuple(sorted(v.keys()))] += 1
print(f"\n── СИГНАТУРЫ ОБЪЕКТОВ (топ-12 из {len(sigs)}) ──", flush=True)
for keys, n in sigs.most_common(12):
    print(f"  {n:>4}x  {','.join(keys)[:150]}", flush=True)

# 2. объекты с ценой
cands = [i for i, v in enumerate(data)
         if isinstance(v, dict) and any("price" in k.lower() for k in v)]
print(f"\n── ОБЪЕКТОВ С ЦЕНОЙ: {len(cands)} ──", flush=True)

# 3. разбор первых трёх по полям
for i in cands[:3]:
    raw = data[i]
    print(f"\n=== объект index={i} ===", flush=True)
    print("RAW:", json.dumps(raw, ensure_ascii=False)[:400], flush=True)
    for k, ref in raw.items():
        if isinstance(ref, int) and 0 <= ref < len(data):
            val = data[ref]
            t = type(val).__name__
            print(f"  {k:<18} ref={ref:<6} -> {t:<5} {json.dumps(val, ensure_ascii=False)[:110]}", flush=True)
        else:
            print(f"  {k:<18} literal={ref}", flush=True)

# 4. окно payload вокруг первого товара
if cands:
    i = cands[0]
    lo, hi = max(0, i - 3), min(len(data), i + 45)
    print(f"\n── ОКНО payload [{lo}:{hi}] ──", flush=True)
    for j in range(lo, hi):
        v = data[j]
        print(f"  [{j}] {type(v).__name__:<5} {json.dumps(v, ensure_ascii=False)[:120]}", flush=True)

# 5. где лежат остатки и скидки
stock_keys, disc_keys = Counter(), Counter()
for v in data:
    if isinstance(v, dict):
        for k in v:
            kl = k.lower()
            if any(x in kl for x in ("stock", "quant", "remain", "avail")):
                stock_keys[k] += 1
            if any(x in kl for x in ("discount", "sale", "percent", "promo")):
                disc_keys[k] += 1
print("\n── ПОЛЯ ОСТАТКА ──", dict(stock_keys) or "НЕТ", flush=True)
print("── ПОЛЯ СКИДКИ ──", dict(disc_keys) or "НЕТ", flush=True)

# 6. числа-кандидаты в цены
nums = [v for v in data if isinstance(v, (int, float)) and 100 <= v <= 500000]
print(f"\n── ЧИСЕЛ 100..500000: {len(nums)}; примеры: {nums[:15]}", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"url": URL, "count": len(data),
               "signatures": [{"n": n, "keys": list(k)} for k, n in sigs.most_common(20)],
               "price_objects": [data[i] for i in cands[:10]],
               "window": data[max(0, cands[0] - 3):cands[0] + 45] if cands else []},
              f, ensure_ascii=False, indent=1)
print("\nитог сохранён: probe_magnit.json", flush=True)
