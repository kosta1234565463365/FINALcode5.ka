# scripts/fix_db_connections.py v1.0 — try/finally в push_notification (закрытие соединения при ошибке)
from pathlib import Path
import shutil

p = Path(__file__).resolve().parent.parent / "core" / "db.py"
s = p.read_text(encoding="utf-8")

start = s.find("def push_notification(")
if start < 0:
    print("❌ push_notification не найдена")
    raise SystemExit(1)
end = s.find("\ndef ", start + 1)
if end < 0:
    end = len(s)
block = s[start:end]

if "    try:" in block:
    print("✅ уже исправлено")
    raise SystemExit(0)

a = "    c = get_conn(); c.execute("
b = "    c.commit(); c.close()"
if a not in block or b not in block:
    print("❌ шаблоны не найдены — ничего не изменено")
    raise SystemExit(1)

nb = block.replace(a, "    c = get_conn()\n    try:\n        c.execute(", 1)
nb = nb.replace(b, "        c.commit()\n    finally:\n        c.close()", 1)

shutil.copy(p, str(p) + ".bak_conn")
p.write_text(s[:start] + nb + s[end:], encoding="utf-8")
print("✅ try/finally добавлен в push_notification; бэкап core/db.py.bak_conn")
