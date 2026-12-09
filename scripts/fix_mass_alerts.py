# scripts/fix_mass_alerts.py — порог массовой скидки + дедуп алертов владельцу
import shutil
from pathlib import Path

# 1) порог: не меньше 2 магазинов, канон 2% сохранён
p = Path("core/notify.py")
s = p.read_text(encoding="utf-8")
old1 = '            GROUP BY d.plu, d.price HAVING cnt > ?""", (city, total * MASS_SHARE)).fetchall()'
new1 = '            GROUP BY d.plu, d.price HAVING cnt >= ?""", (city, max(2, int(total * MASS_SHARE) + 1))).fetchall()'
if new1 in s:
    print("порог уже исправлен")
else:
    assert old1 in s, "❌ якорь порога не найден"
    shutil.copy(p, str(p) + ".bak_mass")
    p.write_text(s.replace(old1, new1, 1), encoding="utf-8")
    print("✅ порог массовой скидки исправлен")

# 2) дедуп по repeat_group за 6 часов
p2 = Path("core/db.py")
s2 = p2.read_text(encoding="utf-8")
old2 = """def add_alert(text, level='info', store_id='', repeat_group='', critical=0):
    c = get_conn(); c.execute("INSERT INTO owner_alerts (ts,level,text,store_id,repeat_group,critical) VALUES(?,?,?,?,?,?)",
        (now_ts(), level, text, store_id, repeat_group, critical)); c.commit(); c.close()"""
new2 = """def add_alert(text, level='info', store_id='', repeat_group='', critical=0):
    c = get_conn()
    try:
        if repeat_group:
            dup = c.execute("SELECT id FROM owner_alerts WHERE repeat_group=? AND ts>?",
                            (repeat_group, now_ts() - 6*3600)).fetchone()
            if dup:
                return
        c.execute("INSERT INTO owner_alerts (ts,level,text,store_id,repeat_group,critical) VALUES(?,?,?,?,?,?)",
            (now_ts(), level, text, store_id, repeat_group, critical)); c.commit()
    finally:
        c.close()"""
if new2 in s2:
    print("дедуп уже исправлен")
else:
    assert old2 in s2, "❌ якорь add_alert не найден"
    shutil.copy(p2, str(p2) + ".bak_mass")
    p2.write_text(s2.replace(old2, new2, 1), encoding="utf-8")
    print("✅ дедуп алертов включён")
