# scripts/fix_ts.py v1.0 — добавляет ts в INSERT notifications (точечная правка core/db.py)
from pathlib import Path
import shutil

p = Path(__file__).resolve().parent.parent / "core" / "db.py"
s = p.read_text(encoding="utf-8")

start = s.find("def push_notification(")
if start < 0:
    print("❌ функция push_notification не найдена")
    raise SystemExit(1)
end = s.find("\ndef ", start + 1)
if end < 0:
    end = len(s)
block = s[start:end]

if ",ts)" in block.replace(" ", ""):
    print("✅ уже исправлено")
    raise SystemExit(0)

b = block
b = b.replace("kind,created_at)", "kind,created_at,ts)")
b = b.replace("VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
b = b.replace("kind, now_ts()))", "kind, now_ts(), now_ts()))")

if b == block:
    print("❌ шаблоны не найдены — ничего не изменено")
    raise SystemExit(1)

shutil.copy(p, str(p) + ".bak_ts")
p.write_text(s[:start] + b + s[end:], encoding="utf-8")
print("✅ ts добавлен в INSERT notifications; бэкап core/db.py.bak_ts")
