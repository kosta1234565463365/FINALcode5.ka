# scripts/wire_notify.py v1.1 — Магнит-демон генерирует уведомления не чаще раза в 30 мин
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
P = ROOT / "collector" / "magnit_daemon.py"
if not P.exists():
    print("❌ collector/magnit_daemon.py не найден"); sys.exit(1)
s = P.read_text(encoding="utf-8")

MARK = "уведомлений поставлено"
A = "        rm = retention(c, a.retention_days)"
B = '''        # генерация уведомлений: не чаще раза в 30 мин (ритм ближе к канонным волнам)
        try:
            _r = c.execute("SELECT v FROM settings WHERE k='magnit_notify_ts'").fetchone()
            _lastn = int((_r["v"] if _r else "0") or 0)
            _now = int(time.time())
            if _now - _lastn >= 1800:
                from core import notify as _notify
                _n = _notify.build_notifications()
                c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES (?,?)",
                          ("magnit_notify_ts", str(_now)))
                c.commit()
                log(f"уведомлений поставлено: {_n}")
        except Exception as e:
            log(f"notify: {str(e)[:90]}")
''' + A

if MARK in s:
    print("✅ уже подключено"); sys.exit(0)
if A not in s:
    print("❌ якорь retention не найден")
    print("   пришли: grep -n 'retention(c' collector/magnit_daemon.py")
    sys.exit(1)
shutil.copy(P, str(P) + ".bak_notify")
P.write_text(s.replace(A, B, 1), encoding="utf-8")
print("✅ notify подключён к Магнит-демону, троттлинг 30 мин")
print(f"   бэкап: {P.name}.bak_notify")
