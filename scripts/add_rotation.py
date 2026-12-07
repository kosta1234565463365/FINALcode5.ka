# scripts/add_rotation.py v1.0 — ротация магазинов в full_pass (бюджет запросов)
from pathlib import Path
import shutil

p = Path(__file__).resolve().parent.parent / "collector" / "runner.py"
s = p.read_text(encoding="utf-8")

if "ротация:" in s:
    print("✅ уже исправлено")
    raise SystemExit(0)

start = s.find("def full_pass(")
if start < 0:
    print("❌ full_pass не найден")
    raise SystemExit(1)

anchor = "    stores = full_stores()\n"
idx = s.find(anchor, start)
if idx < 0:
    print("❌ якорь stores = full_stores() не найден")
    raise SystemExit(1)

block = (
    '    # ротация: подписанные каждую волну + N остальных по кругу (бюджет запросов)\n'
    '    try:\n'
    '        have = {x[0] for x in stores}\n'
    '        _c = db.get_conn()\n'
    '        pool = [r["store_id"] for r in _c.execute(\n'
    '            "SELECT store_id FROM stores WHERE store_id NOT LIKE \'OSM%\' "\n'
    '            "AND status IN (\'active\',\'expected\') ORDER BY store_id").fetchall()]\n'
    '        _c.close()\n'
    '        pool = [x for x in pool if x not in have]\n'
    '        if pool:\n'
    '            per = int(db.sget("rot_per_wave", "2") or 2)\n'
    '            cur = int(db.sget("rot_cursor", "0") or 0)\n'
    '            take = [pool[(cur + i) % len(pool)] for i in range(min(per, len(pool)))]\n'
    '            db.sset("rot_cursor", str((cur + per) % len(pool)))\n'
    '            stores = list(stores) + [(x, "") for x in take]\n'
    '            logger.info(f"[Runner] ротация: +{len(take)} {take}")\n'
    '    except Exception as e:\n'
    '        logger.warning(f"[Runner] ротация: {e}")\n'
)

shutil.copy(p, str(p) + ".bak_rot")
p.write_text(s[:idx + len(anchor)] + block + s[idx + len(anchor):], encoding="utf-8")
print("✅ ротация добавлена; бэкап collector/runner.py.bak_rot")
