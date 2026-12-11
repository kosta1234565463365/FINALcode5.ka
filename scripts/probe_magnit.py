# scripts/probe_magnit.py v9.0 — вскрытие реестра магазинов: поиск точного тела в JS
import gzip
import io
import os
import re
import time
import urllib.request

SITE = "https://magnit.ru"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
OUT = "/tmp/jsreg"
os.makedirs(OUT, exist_ok=True)


def get(url, timeout=25):
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip",
            "Accept-Language": "ru-RU,ru;q=0.9", "Referer": SITE + "/",
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return r.status, raw.decode("utf-8", "ignore")
    except Exception as e:
        return 0, str(e)[:120]


def abs_url(u):
    if u.startswith("http"):
        return u
    if u.startswith("//"):
        return "https:" + u
    return SITE + (u if u.startswith("/") else "/" + u)


print("=== ВСКРЫТИЕ РЕЕСТРА МАГАЗИНОВ v9.0 ===", flush=True)

pages = ["/shops", "/", "/promo"]
chunk_urls = set()
for p in pages:
    st, html = get(SITE + p)
    print(f"{p}: [{st}] {len(html)} байт", flush=True)
    if st != 200:
        continue
    for u in re.findall(r'(?:src|href)="([^"]+\.js)"', html):
        chunk_urls.add(abs_url(u))
    for u in re.findall(r'["\'`]([^"\'`]+\.js)["\'`]', html):
        if len(u) < 160:
            chunk_urls.add(abs_url(u))
    time.sleep(0.5)

print(f"\nJS-ссылок из HTML: {len(chunk_urls)}", flush=True)

old = [f"/tmp/{n}" for n in os.listdir("/tmp") if n.startswith("j_") and n.endswith(".js")]
print(f"старых чанков: {len(old)}", flush=True)

texts = {}
for f in old:
    try:
        texts[f] = open(f, encoding="utf-8", errors="ignore").read()
    except Exception:
        pass

for f, s in list(texts.items()):
    for u in re.findall(r'["\'`]([^"\'`]{3,120}\.js)["\'`]', s):
        if "_nuxt" in u or "assets" in u or u.startswith("./") or u.startswith("/"):
            chunk_urls.add(abs_url(u.lstrip(".")))

print(f"всего кандидатов: {len(chunk_urls)}", flush=True)

downloaded = 0
for i, u in enumerate(sorted(chunk_urls)):
    if downloaded >= 70:
        print("лимит 70 чанков достигнут", flush=True)
        break
    name = os.path.join(OUT, re.sub(r"[^A-Za-z0-9_.-]", "_", u)[-90:])
    if os.path.exists(name):
        try:
            texts[name] = open(name, encoding="utf-8", errors="ignore").read()
            continue
        except Exception:
            pass
    st, s = get(u)
    if st == 200 and len(s) > 200:
        open(name, "w", encoding="utf-8").write(s)
        texts[name] = s
        downloaded += 1
    time.sleep(0.35)

print(f"скачано новых: {downloaded} | всего в анализе: {len(texts)}", flush=True)

KEY = "stores-facade/search"
print(f"\n── ИЩЕМ {KEY} ──", flush=True)
wrappers = []
for f, s in texts.items():
    for mt in re.finditer(re.escape(KEY), s):
        head = s[max(0, mt.start() - 300):mt.start()]
        tail = s[mt.start():mt.start() + 220]
        names = re.findall(r"([A-Za-z_$][\w$]*)\s*=\s*\(", head)
        print(f"\n== {os.path.basename(f)}", flush=True)
        print("   до:", head[-170:].replace("\n", " "), flush=True)
        print("   после:", tail.replace("\n", " ")[:200], flush=True)
        if names:
            wrappers.append((f, names[-1]))

print(f"\nврапперов найдено: {len(wrappers)}", flush=True)

print("\n── ВЫЗОВЫ ВРАППЕРОВ ──", flush=True)
calls = 0
for f, name in wrappers:
    s = texts[f]
    for c in re.finditer(r"(?<![\w$])" + re.escape(name) + r"\s*\(", s):
        a = max(0, c.start() - 420)
        b = min(len(s), c.end() + 520)
        frag = s[a:b].replace("\n", " ")
        if KEY in frag:
            continue
        calls += 1
        print(f"\n[{calls}] {os.path.basename(f)} :: {name}", flush=True)
        print("   ", frag[:900], flush=True)
        if calls >= 8:
            break
    if calls >= 8:
        break
print(f"\nвызовов: {calls}", flush=True)

print("\n── КЛЮЧИ ТЕЛА ВО ВСЕХ ЧАНКАХ ──", flush=True)
for kw in ["geo_bounding_box", "geoBoundingBox", "cityFIASID", "cityFiasId",
           "topLeft", "top_left", "bottomRight", "onlyOffline", "deliveryType",
           "storeTypes", "aggregations"]:
    hit = 0
    for f, s in texts.items():
        for mt in re.finditer(re.escape(kw), s):
            a = max(0, mt.start() - 170)
            b = min(len(s), mt.end() + 230)
            frag = s[a:b].replace("\n", " ")
            if any(x in frag for x in ("props:", "emits:", "class:", "data-v-")):
                continue
            hit += 1
            print(f"\n{kw} :: {os.path.basename(f)}", flush=True)
            print("   ", frag[:420], flush=True)
            break
        if hit:
            break
    if not hit:
        print(f"{kw}: нет", flush=True)

print("\n" + "=" * 54, flush=True)
print(f"чанков: {len(texts)} | врапперов: {len(wrappers)} | вызовов: {calls}", flush=True)
print("если вызовов 0 — компонент выбора магазина в отдельном чанке,", flush=True)
print("нужно открыть /shops в браузоне и снять запрос из Network", flush=True)
