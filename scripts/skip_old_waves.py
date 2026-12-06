# scripts/skip_old_waves.py v1.0 — пропуск просроченных волн (точечный патч collector/runner.py)
from pathlib import Path
import shutil

p = Path(__file__).resolve().parent.parent / "collector" / "runner.py"
s = p.read_text(encoding="utf-8")

if "просрочена — пропуск" in s:
    print("✅ уже исправлено")
    raise SystemExit(0)

anchor = '            logger.info(f"[Runner] === ВОЛНА {n} в {wave[\'actual_time\']} ===")'
if anchor not in s:
    print("❌ якорь не найден — ничего не изменено")
    raise SystemExit(1)

block = (
    '            _t = time.localtime()\n'
    '            _now_min = _t.tm_hour * 60 + _t.tm_min\n'
    '            try:\n'
    '                _hh, _mm = str(wave["actual_time"]).split(":")\n'
    '                _wave_min = int(_hh) * 60 + int(_mm)\n'
    '            except Exception:\n'
    '                _wave_min = _now_min\n'
    '            if _now_min - _wave_min > 20:\n'
    '                logger.info(f"[Runner] волна {n} просрочена — пропуск без сканирования")\n'
    '                scheduler.mark_wave_executed(n)\n'
    '                time.sleep(2)\n'
    '                continue\n'
)

shutil.copy(p, str(p) + ".bak_waves")
p.write_text(s.replace(anchor, block + anchor, 1), encoding="utf-8")
print("✅ пропуск просроченных волн добавлен; бэкап collector/runner.py.bak_waves")
