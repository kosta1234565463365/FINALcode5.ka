# scripts/probe_magnit.py v6.0 — парсим акции Магнита + пагинация + остатки
import json, re, gzip, time, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BASE = "https://magnit.ru"
URL = BASE + "/promo-catalog/25-myaso-ptitsa-kolbasyi"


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
    if depth > 6:
        return None
    if not isinstance(i, int):
        return i
    if i < 0 or i >= len(data):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: deref(data, x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [deref(data, x, depth + 1) for x in v[:20]]
    return v


def money(s):
    if not isinstance(s, str):
        return None
    s = s.replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except Exception:
        return None


def percent(s):
    if not isinstance(s, str):
        return None
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else None


def plu_of(img):
    if not isinstance(img, str):
        return ""
    m = re.search(r"/(\d{6,13})", img.rsplit("/", 1)[-1])
    return m.group(1) if m else ""


def parse(html):
    data = payload(html)
    if not data:
        return None, None, []
    gi = None
    for i, v in enumerate(data):
        if isinstance(v, dict) and "goods" in v and "pagination" in v:
            gi = i
            break
    if gi is None:
        return data, None, []
    g = deref(data, gi)
    items = g.get("goods") or []
    pag = g.get("pagination")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append({
            "promo_id": it.get("id"),
            "plu": plu_of(it.get("image")),
            "name": it.get("title"),
            "price": money(it.get("price")),
            "old": money(it.get("oldPrice")),
            "pct": percent(it.get("salePercent")),
            "type": it.get("promoType"),
            "badge": it.get("badge"),
            "from": it.get("startDate"),
            "to": it.get("endDate"),
            "link": it.get("link"),
        })
    return data, pag, out


print("=== МАГНИТ: АКЦИИ v6.0 ===", flush=True)
st, html, dt = get(URL)
print(f"[{'OK ' if st == 200 else 'FAIL'}] стр.1 | HTTP {st} | {dt:.1f}s | {len(html)} симв", flush=True)
data, pag, items = parse(html)
print("ПАГИНАЦИЯ:", json.dumps(pag, ensure_ascii=False) if pag else "нет", flush=True)
print(f"ТОВАРОВ НА СТРАНИЦЕ: {len(items)}", flush=True)

for it in items[:8]:
    p = f"{it['price']}₽" if it["price"] else "—"
    o = f"{it['old']}₽" if it["old"] else "—"
    pc = f"-{it['pct']}%" if it["pct"] else "—"
    print(f"  PLU {it['plu'] or '?':<11} {pc:>5} {p:>10} (было {o:>10}) тип={it['type']} до {it['to']} | {str(it['name'])[:44]}", flush=True)

deep = [x for x in items if x["pct"] and x["pct"] >= 40]
print(f"СО СКИДКОЙ >=40%: {len(deep)} из {len(items)}", flush=True)
time.sleep(2.5)

# пагинация
print("\n── ПРОБА СТРАНИЦЫ 2 ──", flush=True)
try:
    st2, h2, dt2 = get(URL + "?page=2")
    _, pag2, it2 = parse(h2)
    ids1 = {x["promo_id"] for x in items}
    ids2 = {x["promo_id"] for x in it2}
    print(f"[{'OK ' if st2 == 200 else 'FAIL'}] HTTP {st2} | товаров {len(it2)} | новых {len(ids2 - ids1)}", flush=True)
    print("ПАГИНАЦИЯ 2:", json.dumps(pag2, ensure_ascii=False) if pag2 else "нет", flush=True)
except Exception as e:
    print("FAIL:", str(e)[:120], flush=True)
time.sleep(2.5)

# ищем остатки на странице товара
link = next((x["link"] for x in items if x["link"]), None)
if link:
    print("\n── СТРАНИЦА ТОВАРА (ищем остаток) ──", flush=True)
    try:
        st3, h3, dt3 = get(BASE + link)
        print(f"[{'OK ' if st3 == 200 else 'FAIL'}] HTTP {st3} | {len(h3)} симв", flush=True)
        d3 = payload(h3)
        if d3:
            keys = set()
            for v in d3:
                if isinstance(v, dict):
                    for k in v:
                        kl = k.lower()
                        if any(x in kl for x in ("stock", "quant", "remain", "avail", "balance", "shop", "store")):
                            keys.add(k)
            print("ПОЛЯ ОСТАТКА/МАГАЗИНА:", sorted(keys) or "НЕТ", flush=True)
            nums = [v for v in d3 if isinstance(v, str) and re.fullmatch(r"\d{6}", v)]
            print("КОДЫ МАГАЗИНОВ (6 цифр):", sorted(set(nums))[:10] or "нет", flush=True)
    except Exception as e:
        print("FAIL:", str(e)[:120], flush=True)

print("\n" + "=" * 46, flush=True)
if items:
    print("✅✅ АКЦИИ МАГНИТА ПАРСЯТСЯ БЕЗ БРАУЗЕРА", flush=True)
    print(f"✅ товаров: {len(items)} | с ценой: {len([x for x in items if x['price']])} | >=40%: {len(deep)}", flush=True)
    print("✅ PLU из картинок" if any(x["plu"] for x in items) else "⚠️ PLU не извлёкся", flush=True)
    print("✅ даты акций есть" if any(x["to"] for x in items) else "⚠️ дат нет", flush=True)
else:
    print("❌ товары не распознаны — пришли вывод", flush=True)

with open("/opt/5ka_bot/probe_magnit.json", "w") as f:
    json.dump({"pagination": pag, "items": items}, f, ensure_ascii=False, indent=1)
print("итог: probe_magnit.json", flush=True)
