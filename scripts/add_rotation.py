# scripts/add_rotation.py v2.0 — ротация X5: только pyaterochka, без OSM, темп настраиваемый
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
P = ROOT / "collector" / "runner.py"

ANCHOR = "    stores = full_stores()\n"
MARK = "ротация X5:"

BLOCK = '''    # ротация X5: подписанные каждую волну + N остальных по кругу (бюджет запросов)
    try:
        have = {x[0] for x in stores}
        _c = db.get_conn()
        pool = [r["store_id"] for r in _c.execute(
            "SELECT store_id FROM stores WHERE network=? AND store_id NOT LIKE 'OSM%' "
            "AND status IN ('active','expected') ORDER BY COALESCE(last_ping,0) ASC",
            (NET,)).fetchall()]
        _c.close()
        pool = [x for x in pool if x not in have]
        if pool:
            per = max(1, int(db.sget("rot_per_wave", "50") or 50))
            take = pool[:per]
            _c = db.get_conn()
            _c.execute("UPDATE stores SET last_ping=? WHERE store_id IN (%s)"
                       % ",".join("?" * len(take)), (db.now_ts(), *take))
            _c.commit(); _c.close()
            stores = list(stores) + [(x, "") for x in take]
            logger.info(f"[Runner] ротация X5: +{len(take)} из очереди {len(pool)}")
    except Exception as e:
        logger.warning(f"[Runner] ротация X5: {e}")
'''


def status():
    sys.path.insert(0, str(ROOT))
    from core import db
    c = db.get_conn()
    per = int(db.sget("rot_per_wave", "50") or 50)
    tot = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                       AND store_id NOT LIKE 'OSM%' AND status IN ('active','expected')""").fetchone()["c"]
    osm = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
    act = c.execute("SELECT COUNT(*) c FROM stores WHERE network='pyaterochka' AND status='active'").fetchone()["c"]
    day = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                       AND COALESCE(last_ping,0) > ?""", (db.now_ts() - 86400,)).fetchone()["c"]
    c.close()
    waves = 9
    print(f"ротация X5: темп {per}/волну × {waves} волн = {per*waves}/сутки")
    print(f"пул (без OSM): {tot} | active: {act} | заглушек OSM в базе: {osm}")
    print(f"попыток за сутки: {day}")
    if per * waves:
        print(f"полный круг за ~{tot/(per*waves):.1f} суток")
    print("сменить темп: venv/bin/python scripts/add_rotation.py --per 80")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=0, help="точек на волну")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()

    if a.per:
        sys.path.insert(0, str(ROOT))
        from core import db
        db.sset("rot_per_wave", str(max(1, a.per)))
        print(f"✅ темп ротации: {a.per} точек на волну")
    if a.status:
        status()
        return

    if not P.exists():
        print("❌ collector/runner.py не найден"); sys.exit(1)
    s = P.read_text(encoding="utf-8")
    if MARK in s:
        print("✅ ротация уже установлена")
        status()
        return
    if ANCHOR not in s:
        print("❌ якорь stores = full_stores() не найден")
        print("   пришли: sed -n '/def full_pass/,/^def /p' collector/runner.py")
        sys.exit(1)
    if "NET = " not in s:
        print("❌ в runner.py нет константы NET — сначала изоляция сетей (v4.4)")
        sys.exit(1)
    shutil.copy(P, str(P) + ".bak_rot2")
    P.write_text(s.replace(ANCHOR, ANCHOR + BLOCK, 1), encoding="utf-8")
    print("✅ ротация X5 установлена (только pyaterochka, без OSM)")
    print(f"   бэкап: {P.name}.bak_rot2")
    status()


if __name__ == "__main__":
    main()
