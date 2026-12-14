# scripts/probe_img.py v1.0 — ищем поле картинки в API Магнита и проверяем доступность
import json
import re
import sys
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

CODE = "303857"
IMG_RE = re.compile(r"img|image|photo|picture|media|icon|thumb|cdn|\.jpg|\.png|\.webp", re.I)


def walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o[:3]):
            yield from walk(v, f"{path}[{i}]")
    else:
        yield path, o


def hunt(js, label):
    print(f"\n── {label}: кандидаты в картинки ──", flush=True)
    hits = {}
    for path, val in walk(js):
        s = str(val)
        if IMG_RE.search(path) or (isinstance(val, str) and IMG_RE.search(s)):
            if path not in hits:
                hits[path] = s
    if not hits:
        print("   ничего не найдено", flush=True)
    for p, v in list(hits.items())[:25]:
        print(f"   {p} = {v[:110]}", flush=True)
    return hits


def check(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": m.UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            ct = r.headers.get("Content-Type", "")
            data = r.read(200000)
            print(f"   [{r.status}] {ct} · {len(data)} байт · {url[:96]}", flush=True)
            return r.status == 200 and ct.startswith("image")
    except Exception as e:
        print(f"   [ERR] {str(e)[:80]} · {url[:96]}", flush=True)
        return False


print("=== ПОИСК КАРТИНКИ МАГНИТА v1.0 ===", flush=True)
body = {"pagination": {"limit": 5, "offset": 0},
        "sort": {"type": "discount", "order": "desc"},
        "storeCode": CODE, "catalogType": "1", "storeType": "1",
        "includeAdultGoods": True,
        "filters": m.ONLY_DISCOUNT}
st, js = m._request("POST", "/v2/goods/search", body=body)
print(f"\nкаталог [{st}]", flush=True)
items = (js.get("items") or []) if isinstance(js, dict) else []
if not items:
    print("❌ товаров нет — дальше некуда", flush=True)
    raise SystemExit(1)

first = items[0]
print(f"\n── ВСЕ КЛЮЧИ ПЕРВОГО ТОВАРА ({len(first)}) ──", flush=True)
print("   " + ", ".join(sorted(first.keys())), flush=True)
print("\n── ПЕРВЫЙ ТОВАР ЦЕЛИКОМ ──", flush=True)
print(json.dumps(first, ensure_ascii=False, indent=1)[:2600], flush=True)

cand = hunt(js, "каталог /v2/goods/search")

plu = str(first.get("productId") or first.get("id") or "")
m._pause()
st2, js2 = m._request("GET", f"/v2/goods/{plu}/stores/{CODE}",
                      query={"storetype": "1", "catalogtype": "1"})
print(f"\nкарточка товара [{st2}] plu={plu}", flush=True)
if isinstance(js2, dict) and "message" not in js2:
    print("   ключи: " + ", ".join(sorted(js2.keys())), flush=True)
    cand.update(hunt(js2, "карточка /v2/goods/{plu}/stores/{code}"))

urls = []
for p, v in cand.items():
    if isinstance(v, str) and v.startswith("http"):
        urls.append(v)
    elif isinstance(v, str) and v.startswith("//"):
        urls.append("https:" + v)
    elif isinstance(v, str) and re.search(r"\.(jpg|png|webp)", v, re.I):
        urls.append("https://img.magnit.ru/" + v.lstrip("/"))
urls = list(dict.fromkeys(urls))[:6]

print(f"\n── ПРОВЕРКА ДОСТУПНОСТИ ({len(urls)}) ──", flush=True)
ok = 0
for u in urls:
    if check(u):
        ok += 1
if not urls:
    print("   ссылок нет — картинки в API не отдаются", flush=True)

print("\n" + "=" * 56, flush=True)
print(f"рабочих картинок: {ok}", flush=True)
print("если 0 — берём со страницы товара magnit.ru/product/<plu>-<seo>", flush=True)
