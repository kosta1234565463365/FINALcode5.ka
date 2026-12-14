# scripts/fix_img_chain.py v1.0 — img_url: демон → БД → API → фронт + gzip JSON
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
done, skip = [], []


def patch(path, pairs, label):
    p = ROOT / path
    if not p.exists():
        print(f"❌ нет файла {path}")
        return False
    s = p.read_text(encoding="utf-8")
    orig = s
    for old, new, name in pairs:
        if new in s:
            skip.append(f"{label}:{name}")
            continue
        if old not in s:
            print(f"❌ {label}: якорь «{name}» не найден")
            return False
        s = s.replace(old, new, 1)
        done.append(f"{label}:{name}")
    if s != orig:
        shutil.copy(p, str(p) + ".bak_img")
        p.write_text(s, encoding="utf-8")
    return True


# ── 1. демон: upsert_product принимает и пишет img ──
D = ROOT / "collector" / "magnit_daemon.py"
s = D.read_text(encoding="utf-8")
o = s
if 'def upsert_product(c, plu, name, now, img="")' in s:
    skip.append("daemon:signature")
else:
    s2 = re.sub(r"def upsert_product\(c, plu, name, now\):",
                'def upsert_product(c, plu, name, now, img=""):', s, count=1)
    if s2 == s:
        print("❌ daemon: сигнатура upsert_product не найдена")
        sys.exit(1)
    s = s2
    done.append("daemon:signature")

if "img_url=COALESCE(NULLIF(?,''),img_url)" in s:
    skip.append("daemon:update")
else:
    s2 = re.sub(
        r"UPDATE products SET name=\?, category_name=\?, last_seen_at=\?\s*\n\s*WHERE plu=\?\"\"\", \(name, cat, now, plu\)\)",
        "UPDATE products SET name=?, category_name=?, last_seen_at=?,\n"
        "                     img_url=COALESCE(NULLIF(?,''),img_url)\n"
        '                     WHERE plu=?""", (name, cat, now, img or "", plu))',
        s, count=1)
    if s2 == s:
        print("❌ daemon: UPDATE products не найден — пришли sed -n '/def upsert_product/,/^def /p' collector/magnit_daemon.py")
        sys.exit(1)
    s = s2
    done.append("daemon:update")

if '(plu, "", name, "", cat, img or "", now, now))' in s:
    skip.append("daemon:insert")
else:
    s2 = s.replace('(plu, "", name, "", cat, "", now, now))',
                   '(plu, "", name, "", cat, img or "", now, now))', 1)
    if s2 == s:
        print("❌ daemon: INSERT products не найден")
        sys.exit(1)
    s = s2
    done.append("daemon:insert")

if 'upsert_product(c, x["plu"], x["name"], now, x.get("img_url", ""))' in s:
    skip.append("daemon:call")
else:
    s2 = s.replace('upsert_product(c, x["plu"], x["name"], now)',
                   'upsert_product(c, x["plu"], x["name"], now, x.get("img_url", ""))', 1)
    if s2 == s:
        print("❌ daemon: вызов upsert_product не найден")
        sys.exit(1)
    s = s2
    done.append("daemon:call")

if s != o:
    shutil.copy(D, str(D) + ".bak_img")
    D.write_text(s, encoding="utf-8")

# ── 2. API: тянем img_url и отдаём фронту ──
ok = patch("webapp/api.py", [
    ("               p.promo_type, p.ts, pr.name, pr.category_name,\n",
     "               p.promo_type, p.ts, pr.name, pr.category_name, pr.img_url,\n",
     "select"),
    ('            "name": name, "cat": cat, "emo": product_emo(name, cat),\n',
     '            "name": name, "cat": cat, "emo": product_emo(name, cat),\n'
     '            "img": r["img_url"] or "",\n',
     "pack"),
], "api")
if not ok:
    sys.exit(1)

# ── 3. nginx: gzip для JSON ──
NG = Path("/etc/nginx/nginx.conf")
if NG.exists():
    t = NG.read_text(encoding="utf-8")
    if "gzip_types text/plain application/json" in t and "# gzip_types" not in t:
        skip.append("nginx:gzip")
    else:
        t2 = re.sub(r"^\s*#\s*gzip_types [^\n]*\n",
                    "    gzip_types text/plain text/css application/json application/javascript "
                    "text/xml application/xml application/xml+rss text/javascript image/svg+xml;\n"
                    "    gzip_proxied any;\n    gzip_comp_level 6;\n    gzip_min_length 1024;\n"
                    "    gzip_vary on;\n",
                    t, count=1, flags=re.M)
        if t2 == t:
            print("⚠️ nginx: строка gzip_types не найдена — включи вручную")
        else:
            shutil.copy(NG, str(NG) + ".bak_img")
            NG.write_text(t2, encoding="utf-8")
            done.append("nginx:gzip")

for x in skip:
    print(f"✅ уже было: {x}")
print(f"✅ применено: {', '.join(done) if done else 'нечего'}")
print("   бэкапы: *.bak_img")
