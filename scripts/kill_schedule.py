# scripts/kill_schedule.py v1.0 — снять тихие часы, окно обновления, логику утра
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
done, skip = [], []

CFG = [
    ('REFRESH_WINDOW_START = "08:00"', 'REFRESH_WINDOW_START = "00:00"', "окно API start"),
    ('REFRESH_WINDOW_END = "21:40"', 'REFRESH_WINDOW_END = "23:59"', "окно API end"),
    ('REFRESH_FROM, REFRESH_TO = "08:00", "21:40"',
     'REFRESH_FROM, REFRESH_TO = "00:00", "23:59"', "окно refresh"),
    ('QUIET_FROM, QUIET_TO = "21:30", "06:00"',
     'QUIET_FROM, QUIET_TO = "00:00", "00:00"', "тихие часы"),
    ('SLEEP_START = "21:30"', 'SLEEP_START = "00:00"', "сон start"),
    ('SLEEP_END = "06:00"', 'SLEEP_END = "00:00"', "сон end"),
    ('SLEEP_UNTIL = "06:00"', 'SLEEP_UNTIL = "00:00"', "сон until"),
]


def edit(rel, pairs, label):
    p = ROOT / rel
    if not p.exists():
        print(f"❌ нет файла {rel}"); return False
    s = p.read_text(encoding="utf-8")
    orig = s
    for old, new, name in pairs:
        if new in s:
            skip.append(f"{label}:{name}"); continue
        if old not in s:
            print(f"⚠️ {label}: якорь «{name}» не найден — пропускаю"); continue
        s = s.replace(old, new, 1)
        done.append(f"{label}:{name}")
    if s != orig:
        shutil.copy(p, str(p) + ".bak_nosched")
        p.write_text(s, encoding="utf-8")
    return True


edit("core/config.py", CFG, "config")

N_OLD = '    wave = "morning7" if hour == 7 else ("morning8" if hour == 8 else "normal")'
N_NEW = '    wave = "normal"  # расписание снято: утренних волн больше нет'
edit("core/notify.py", [(N_OLD, N_NEW, "утро 7/8")], "notify")

for x in skip:
    print(f"✅ уже было: {x}")
print(f"✅ применено: {', '.join(done) if done else 'нечего'}")
print("   бэкапы: *.bak_nosched")
