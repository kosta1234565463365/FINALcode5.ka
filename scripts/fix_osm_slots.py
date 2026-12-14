# scripts/fix_osm_slots.py v1.0 — заглушки OSM/L не занимают слоты тарифа
import shutil
import sys
from pathlib import Path

P = Path(__file__).resolve().parent.parent / "bot" / "handlers" / "user_stores.py"
if not P.exists():
    print("❌ bot/handlers/user_stores.py не найден"); sys.exit(1)
s = P.read_text(encoding="utf-8")
orig = s
done, skip = [], []

A1 = "def _ids(uid):\n    return db.get_user_stores(uid)\n"
B1 = (A1 + "\n\n"
      "def _paid_ids(uid):\n"
      '    """Заглушки OSM/L ещё не магазины — слоты тарифа не занимают."""\n'
      '    return [x for x in _ids(uid) if not x.startswith(("OSM", "L"))]\n')
if "_paid_ids" in s:
    skip.append("хелпер")
elif A1 in s:
    s = s.replace(A1, B1, 1); done.append("хелпер")
else:
    print("❌ якорь _ids не найден — пришли sed -n '/^def _ids/,/^def _limit/p' bot/handlers/user_stores.py")
    sys.exit(1)

A2 = "if len(_ids(uid)) >= _limit(uid):"
B2 = "if len(_paid_ids(uid)) >= _limit(uid):"
if A2 in s:
    n = s.count(A2)
    s = s.replace(A2, B2)
    done.append(f"лимит ×{n}")
elif B2 in s:
    skip.append("лимит")
else:
    print("❌ якорь лимита не найден"); sys.exit(1)

A3 = '    txt = "🏪 ТВОИ МАГАЗИНЫ (" + str(len(ids)) + "/" + str(_limit(uid)) + ")\\n"'
B3 = ('    _paid = _paid_ids(uid)\n'
      '    _dead = len(ids) - len(_paid)\n'
      '    txt = "🏪 ТВОИ МАГАЗИНЫ (" + str(len(_paid)) + "/" + str(_limit(uid)) + ")\\n"\n'
      '    if _dead:\n'
      '        txt += "⏳ Ещё " + str(_dead) + " точ. ждёт подтверждения кода — слоты не занимают.\\n"')
if "_dead = len(ids)" in s:
    skip.append("отображение")
elif A3 in s:
    s = s.replace(A3, B3, 1); done.append("отображение")
else:
    print("⚠️ якорь заголовка не найден — счётчик в шапке останется старым (не критично)")

for x in skip:
    print(f"✅ уже было: {x}")
if not done:
    print("нечего менять"); sys.exit(0)
shutil.copy(P, str(P) + ".bak_slots")
P.write_text(s, encoding="utf-8")
print(f"✅ применено: {', '.join(done)}")
print(f"   бэкап: {P.name}.bak_slots  ({len(orig)} → {len(s)} байт)")
