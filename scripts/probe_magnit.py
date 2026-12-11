# scripts/probe_magnit.py v10.0 — цепочка export/import + все API-пути реестра
import os
import re
import glob

FILES = sorted(glob.glob("/tmp/j_*.js") + glob.glob("/tmp/jsreg/*"))
texts = {}
for f in FILES:
    try:
        texts[f] = open(f, encoding="utf-8", errors="ignore").read()
    except Exception:
        pass

print("=== ВСКРЫТИЕ РЕЕСТРА v10.0 ===", flush=True)
print(f"чанков: {len(texts)}", flush=True)

print("\n── 1. ВСЕ API-ПУТИ ПРО МАГАЗИНЫ ──", flush=True)
paths = {}
for f, s in texts.items():
    for mt in re.finditer(r"`(/[A-Za-z0-9_\-/{}$.]{3,90})`", s):
        p = mt.group(1)
        if any(k in p.lower() for k in ("store", "shop", "geo", "city", "address")):
            paths.setdefault(p, os.path.basename(f))
for p in sorted(paths):
    print(f"   {p}   ← {paths[p]}", flush=True)

KEY = "stores-facade/search"
api_files, wrappers = [], []
for f, s in texts.items():
    if KEY in s:
        api_files.append(f)
        head = s[max(0, s.find(KEY) - 300):s.find(KEY)]
        names = re.findall(r"([A-Za-z_$][\w$]*)\s*=\s*\(", head)
        if names:
            wrappers.append((f, names[-1]))
print(f"\nAPI-чанков: {[os.path.basename(x) for x in api_files]}", flush=True)
print(f"врапперы: {[(os.path.basename(f), n) for f, n in wrappers]}", flush=True)

print("\n── 2. EXPORT-ПСЕВДОНИМЫ ──", flush=True)
exported = {}
for f, name in wrappers:
    s = texts[f]
    for mt in re.finditer(r"export\s*\{([^}]{20,4000})\}", s):
        body = mt.group(1)
        for a, b in re.findall(r"([A-Za-z_$][\w$]*)\s+as\s+([A-Za-z_$][\w$]*)", body):
            if a == name:
                exported.setdefault(f, set()).add(b)
                print(f"   {os.path.basename(f)}: {name} → export as {b}", flush=True)
if not exported:
    print("   export-блоков с враппером не найдено", flush=True)

print("\n── 3. IMPORT + ВЫЗОВЫ В ДРУГИХ ЧАНКАХ ──", flush=True)
calls = 0
for f, s in texts.items():
    if f in api_files:
        continue
    aliases = set()
    for mt in re.finditer(r"import\s*\{([^}]{5,3000})\}\s*from\s*[`\"']([^`\"']+)[`\"']", s):
        body, src = mt.group(1), mt.group(2)
        if not any(os.path.basename(af).replace(".js", "") in src for af in api_files):
            continue
        for pair in body.split(","):
            pair = pair.strip()
            m2 = re.match(r"([A-Za-z_$][\w$]*)\s+as\s+([A-Za-z_$][\w$]*)", pair)
            if m2 and any(m2.group(1) in ex for ex in exported.values()):
                aliases.add(m2.group(2))
            elif pair in {x for ex in exported.values() for x in ex}:
                aliases.add(pair)
    if not aliases:
        continue
    print(f"\n== {os.path.basename(f)} алиасы: {sorted(aliases)}", flush=True)
    for al in sorted(aliases):
        for c in re.finditer(r"(?<![\w$])" + re.escape(al) + r"\s*\(", s):
            a = max(0, c.start() - 500)
            b = min(len(s), c.end() + 700)
            frag = s[a:b].replace("\n", " ")
            calls += 1
            print(f"   [{calls}] {frag[:1100]}", flush=True)
            if calls >= 6:
                break
        if calls >= 6:
            break
    if calls >= 6:
        break
print(f"\nвызовов: {calls}", flush=True)

print("\n── 4. ШИРОКИЙ КОНТЕКСТ КАРТЫ ──", flush=True)
for f, s in texts.items():
    if "aggregations:e.aggregations" in s or "aggregations" in s and "yandex-map-key" in s:
        i = s.find("aggregations")
        print(f"== {os.path.basename(f)}", flush=True)
        print(s[max(0, i - 2600):i + 400].replace("\n", " ")[-2900:], flush=True)
        break

print("\n── 5. RADIUS / FIAS / OFFLINE В ЗАПРОСАХ ──", flush=True)
shown = 0
for kw in ["radius", "fias", "FIAS", "OFFLINE", "storeTypes", "deliveryType:"]:
    for f, s in texts.items():
        for mt in re.finditer(re.escape(kw), s):
            a = max(0, mt.start() - 230)
            b = min(len(s), mt.end() + 300)
            frag = s[a:b].replace("\n", " ")
            if any(x in frag for x in ("border-radius", "props:", "data-v-", "emits:",
                                       "class:", "skeleton", "px", "width:")):
                continue
            print(f"\n{kw} :: {os.path.basename(f)}", flush=True)
            print("   ", frag[:520], flush=True)
            shown += 1
            break
        if shown and kw in ("radius", "fias", "FIAS"):
            break
    if shown > 14:
        break

print("\n" + "=" * 54, flush=True)
print(f"путей: {len(paths)} | export-псевдонимов: {sum(len(v) for v in exported.values())} "
      f"| вызовов: {calls}", flush=True)
