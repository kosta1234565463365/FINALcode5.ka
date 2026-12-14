# scripts/add_city_mode.py v1.0 — кнопка «Скидки в городе» + регистрация роутера
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
done, skip = [], []


def patch(rel, pairs, label):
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
        s = s.replace(old, new, 1)
        done.append(f"{label}:{name}")
    if s != orig:
        shutil.copy(p, str(p) + ".bak_city")
        p.write_text(s, encoding="utf-8")
    return True


if not (ROOT / "bot" / "handlers" / "city.py").exists():
    print("❌ сначала загрузи bot/handlers/city.py")
    sys.exit(1)

if not patch("bot/keyboards.py", [
    ('("🔥 Актуальные скидки", "user:actual"),',
     '("🔥 Актуальные скидки", "user:actual"), ("🌆 Скидки в городе", "user:city"),',
     "кнопка"),
], "keyboards"):
    sys.exit(1)

if not patch("bot/main.py", [
    ("from bot.handlers import promo",
     "from bot.handlers import promo\nfrom bot.handlers import city",
     "импорт"),
    ("dp.include_router(fixes.router)",
     "dp.include_router(fixes.router)\n    dp.include_router(city.router)",
     "роутер"),
], "main"):
    sys.exit(1)

for x in skip:
    print(f"✅ уже было: {x}")
print(f"✅ применено: {', '.join(done) if done else 'нечего'}")
print("   бэкапы: *.bak_city")
