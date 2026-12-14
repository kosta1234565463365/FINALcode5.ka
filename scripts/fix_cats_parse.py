# scripts/fix_cats_parse.py v1.0 — запятая внутри названий категорий ломала фильтр
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
done, skip = [], []

ALL = ["Снеки и чипсы", "Хлеб и выпечка", "Вода и напитки", "Сладости",
       "Готовая еда", "Замороженные продукты", "Молочные продукты, яйца",
       "Овощи, фрукты, орехи", "Бакалея", "Мясо, птица, колбасы",
       "Рыба и морепродукты", "Здоровый выбор", "Детские товары",
       "Бытовая химия, уборка", "Красота, гигиена, аптека", "Для животных",
       "Кухня, дом, дача", "Сезонные и прочие"]


def edit(rel, pairs, label):
    p = ROOT / rel
    if not p.exists():
        print(f"❌ нет файла {rel}")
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
        n = s.count(old)
        s = s.replace(old, new)
        done.append(f"{label}:{name}" + (f"×{n}" if n > 1 else ""))
    if s != orig:
        shutil.copy(p, str(p) + ".bak_cats")
        p.write_text(s, encoding="utf-8")
    return True


# 1. config: полный список 18 канонов
CFG_ANCHOR = "STABLE_DAYS = 7; STABLE_TOL = 0.03; STABLE_MIN_OBS = 3"
CFG_BLOCK = ("ALL_CATS = [\n" +
             "".join(f'    "{x}",\n' for x in ALL) + "]\n\n" + CFG_ANCHOR)
if not edit("core/config.py", [(CFG_ANCHOR, CFG_BLOCK, "ALL_CATS")], "config"):
    sys.exit(1)

# 2. db: парсер + cats_on через него
DB_OLD = ('def cats_on(u):\n'
          '    raw = (u["cats_on"] or "") if u else ""\n'
          '    return [s for s in raw.split(",") if s] or list(DEFAULT_CATS)\n')
DB_NEW = ('def parse_cats(raw):\n'
          '    """cats_on разделён запятой, но внутри названий категорий тоже есть запятые.\n'
          '    Жадно склеиваем куски до совпадения с одним из 18 канонов."""\n'
          '    from core.config import ALL_CATS\n'
          '    s = (raw or "").strip()\n'
          '    if not s or s == "!":\n'
          '        return []\n'
          '    known = set(ALL_CATS)\n'
          '    out, buf = [], ""\n'
          '    for part in s.split(","):\n'
          '        p = part.strip()\n'
          '        if not p:\n'
          '            continue\n'
          '        cand = (buf + ", " + p) if buf else p\n'
          '        if cand in known:\n'
          '            out.append(cand); buf = ""\n'
          '        elif p in known:\n'
          '            out.append(p); buf = ""\n'
          '        else:\n'
          '            buf = cand\n'
          '    return out\n'
          '\n'
          '\n'
          'def cats_on(u):\n'
          '    raw = (u["cats_on"] or "") if u else ""\n'
          '    return parse_cats(raw) or list(DEFAULT_CATS)\n')
if not edit("core/db.py", [(DB_OLD, DB_NEW, "parse_cats")], "db"):
    sys.exit(1)

# 3. user.py + fixes.py: _cats_raw через парсер
RAW_OLD = ('def _cats_raw(u):\n'
           '    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)\n'
           '    return [] if raw == [OFF] else raw\n')
RAW_NEW = ('def _cats_raw(u):\n'
           '    return db.parse_cats(u["cats_on"]) if u["cats_on"] else list(cfg.DEFAULT_CATS)\n')
for rel, lbl in (("bot/handlers/user.py", "user"), ("bot/handlers/fixes.py", "fixes")):
    if not edit(rel, [(RAW_OLD, RAW_NEW, "_cats_raw")], lbl):
        sys.exit(1)

# 4. operator.py: два чтения категорий клиента
OP_OLD = '    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)'
OP_NEW = '    raw = db.parse_cats(u["cats_on"]) or list(cfg.DEFAULT_CATS)'
if not edit("bot/handlers/operator.py", [(OP_OLD, OP_NEW, "cfg_cat")], "operator"):
    sys.exit(1)

for x in skip:
    print(f"✅ уже было: {x}")
print(f"✅ применено: {', '.join(done) if done else 'нечего'}")
print("   бэкапы: *.bak_cats")
