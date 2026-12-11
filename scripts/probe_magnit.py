# scripts/probe_magnit.py v5.1 — структура промо-каталога Магнита
import json, re, gzip, time, urllib.request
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


def payload(html):
    m = re.search(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            return json.loads(m.group(1)), "NUXT_DATA"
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


def j(v, n=110):
    try:
        return json.dumps(v, ensure_ascii=False)[:n]
    except Exception:
        return str(v)[:n]


print("=== МАГНИТ: СТРУКТУРА v5.1 ===", flush=True)
try:
    st, html, dt = get(URL)
    print(f"[{'OK ' if st == 200 else 'FAIL'}] HTTP {st} | {dt:.1f}s | {len(html)} симв", flush=True)
except Exception as e:
    print("[FAIL] скачивание:", str(e)[:150], flush=True)
    raise SystemExit(1)

data, src = payload(html)
if not data:
    print("[FAIL] payload не найден", flush=True)
    raise SystemExit(1)
print(f"[OK ] payload: {len(data)} элементов ({src})", flush=True)

sigs = Counter()
for v in data:
    if isinstance(v, dict):
        sigs[tuple(sorted(v.keys()))] += 1
print(f"\n── СИГНАТУРЫ (топ-12 из {len(sigs)}) ──", flush=True)
for keys, n in sigs.most_common(12):
    print(f"  {n:>4}x  {','.join(keys)[:140]}", flush=True)

cands = [i for i, v in enumerate(data)
         if isinstance(v, dict) and any("price" in k.lower() for k in v)]
print(f"\n── ОБЪЕКТОВ С ЦЕНОЙ: {len(cands)} ──", flush=True)

for i in cands[:3]:
    raw = data[i]
    print(f"\n=== index={i} ===", flush=True)
    print("RAW:", j(raw, 380), flush=True)
    for k, ref in raw.items():
        if isinstance(ref, int) and 0 <= ref < len(data):
            val = data[ref]
            print(f"  {k:<16} ref={ref:<6} {type(val).__name__:<5} {j(val)}", flush=True)
        else:
            print(f"  {k:<16} literal={ref}", flush=True)

if cands:
    i = cands[0]
    lo, hi = max(0, i - 2), min(len(data), i + 42)
    print(f"\n── ОКНО [{lo}:{hi}] ──", flush=True)
    for k in range(lo, hi):
        print(f"  [{k}] {type(data[k]).__name__:<5} {j(data[k], 115)}", flush=True)

sk, dk = Counter(), Counter()
for v in data:
    if isinstance(v, dict):
        for k in v:
            kl = k.lower()
            if any(x in kl for x in ("stock", "quant", "remain", "avail")):
                sk[k] += 1
            if any(x in kl for x in ("discount", "sale", "percent", "promo")):
                dk[k] += 1
print("\n── ПОЛЯ ОСТАТКА ──", dict(sk) or "НЕТ", flush=True)
print("── ПОЛЯ СКИДКИ ──", dict(dk) or "НЕТ", flush=True)

nums = [v for v in data if isinstance(v, (int, float)) and 100 <= v <= 500000]
print(f"\n── ЧИСЕЛ 100..500000: {len(nums)}; примеры: {nums[:15]}", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"url": URL, "n": len(data),
               "sigs": [{"n": n, "keys": list(k)} for k, n in sigs.most_common(20)],
               "objs": [data[i] for i in cands[:10]],
               "window": data[max(0, cands[0] - 2):cands[0] + 42] if cands else []},
              f, ensure_ascii=False, indent=1)
print("\nитог: probe_magnit.json", flush=True)
