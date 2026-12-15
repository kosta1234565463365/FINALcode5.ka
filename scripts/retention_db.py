# scripts/retention_db.py v1.0 — ретенция БД: последняя строка пары неприкосновенна
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db


def fmt(n):
    return f"{n:,}".replace(",", " ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="реально удалить")
    ap.add_argument("--api-days", type=int, default=3, help="хранить api-историю, дней")
    ap.add_argument("--base-days", type=int, default=10, help="хранить base-наблюдения, дней")
    ap.add_argument("--vacuum", action="store_true", help="сжать файл после удаления")
    a = ap.parse_args()

    c = db.get_conn()
    now = int(time.time())
    cut_api = now - a.api_days * 86400
    cut_base = now - a.base_days * 86400

    total = c.execute("SELECT COUNT(*) c FROM prices").fetchone()["c"]
    pairs = c.execute("SELECT COUNT(*) c FROM (SELECT 1 FROM prices GROUP BY store_id, plu)").fetchone()["c"]
    print("=== РЕТЕНЦИЯ БД v1.0 ===", flush=True)
    print(f"строк: {fmt(total)} | уникальных пар: {fmt(pairs)}", flush=True)
    print(f"окна: api {a.api_days} дн · base {a.base_days} дн · последняя строка пары — всегда", flush=True)
    print(f"режим: {'ЗАПИСЬ' if a.apply else 'DRY-RUN (ничего не удаляется)'}", flush=True)

    c.execute("CREATE TEMP TABLE IF NOT EXISTS _keep(id INTEGER PRIMARY KEY)")
    c.execute("DELETE FROM _keep")
    t0 = time.time()
    c.execute("INSERT INTO _keep SELECT MAX(id) FROM prices GROUP BY store_id, plu")
    kept = c.execute("SELECT COUNT(*) c FROM _keep").fetchone()["c"]
    print(f"защищено последних строк: {fmt(kept)} ({time.time()-t0:.1f} с)", flush=True)

    q_api = """SELECT COUNT(*) c FROM prices p LEFT JOIN _keep k ON k.id=p.id
               WHERE p.source='api' AND p.ts<? AND k.id IS NULL"""
    q_base = """SELECT COUNT(*) c FROM prices p LEFT JOIN _keep k ON k.id=p.id
                WHERE p.source='base' AND p.ts<? AND k.id IS NULL"""
    n_api = c.execute(q_api, (cut_api,)).fetchone()["c"]
    n_base = c.execute(q_base, (cut_base,)).fetchone()["c"]
    print(f"\nк удалению api  (старше {a.api_days} дн): {fmt(n_api)}", flush=True)
    print(f"к удалению base (старше {a.base_days} дн): {fmt(n_base)}", flush=True)
    print(f"останется: {fmt(total - n_api - n_base)}", flush=True)

    deep_before = c.execute("""SELECT COUNT(*) c FROM (
        SELECT 1 FROM prices GROUP BY store_id, plu HAVING COUNT(*)>=3)""").fetchone()["c"]
    print(f"\nпар с ≥3 наблюдениями сейчас: {fmt(deep_before)}", flush=True)

    if not a.apply:
        print("\nдля удаления: --apply [--vacuum]", flush=True)
        c.close()
        return

    t0 = time.time()
    c.execute("""DELETE FROM prices WHERE id IN (
        SELECT p.id FROM prices p LEFT JOIN _keep k ON k.id=p.id
        WHERE p.source='api' AND p.ts<? AND k.id IS NULL)""", (cut_api,))
    c.execute("""DELETE FROM prices WHERE id IN (
        SELECT p.id FROM prices p LEFT JOIN _keep k ON k.id=p.id
        WHERE p.source='base' AND p.ts<? AND k.id IS NULL)""", (cut_base,))
    c.commit()
    left = c.execute("SELECT COUNT(*) c FROM prices").fetchone()["c"]
    deep_after = c.execute("""SELECT COUNT(*) c FROM (
        SELECT 1 FROM prices GROUP BY store_id, plu HAVING COUNT(*)>=3)""").fetchone()["c"]
    print(f"\n✅ удалено {fmt(total-left)} за {time.time()-t0:.1f} с | осталось {fmt(left)}", flush=True)
    print(f"пар с ≥3 наблюдениями после: {fmt(deep_after)}", flush=True)
    c.execute("DROP TABLE IF EXISTS _keep")
    c.close()

    if a.vacuum:
        import sqlite3
        from core.config import DB_PATH
        p = Path(DB_PATH)
        before = p.stat().st_size / 1048576
        print("VACUUM (может занять минуты)…", flush=True)
        v = sqlite3.connect(str(p), timeout=120)
        v.execute("VACUUM")
        v.close()
        after = p.stat().st_size / 1048576
        print(f"✅ файл: {before:.0f} МБ → {after:.0f} МБ", flush=True)
    print("=== готово ===", flush=True)


if __name__ == "__main__":
    main()
