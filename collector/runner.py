# collector/runner.py v2.1 CANON — волны, задачи (+ping), барьер, статусы, очистка, бэкап, watchdog
import time, logging, sys, zipfile, hashlib
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db, tasks, notify
from core.config import (MSK, BASE_DIR, CLEANUP_TIME, CLEANUP_DAYS, BACKUP_TIME,
                         WATCHDOG_EMPTY, ACTIVE_NODATA_DAYS, EXPECTED_PING_DAYS,
                         CHRONIC_COUNT, CHRONIC_DAYS)
from collector.browser import BrowserManager
from collector.fetcher import Fetcher
from collector import scheduler, baselines

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("runner")

def _now(): return datetime.now(MSK)

def full_stores():
    c = db.get_conn()
    rows = c.execute("""SELECT DISTINCT s.store_id, s.address FROM stores s
        WHERE s.status='active' OR s.store_id IN (
            SELECT us.store_id FROM user_stores us JOIN users u ON u.user_id=us.user_id
            WHERE u.active_until > ?)""", (db.now_ts(),)).fetchall()
    c.close()
    if not rows:
        rows = db.stores_by_status("active") + db.stores_by_status("expected")
    return [(r["store_id"], r["address"]) for r in rows]

def full_pass(f):
    stores = full_stores()
    if not stores:
        logger.warning("[Runner] нет магазинов"); return 0
    total = 0
    for sid, addr in stores:
        try:
            n, ok = f.scan_store(sid); total += n
            logger.info(f"[Runner] {sid}: {n} (ok={ok})")
        except Exception as e:
            logger.error(f"[Runner] {sid}: {e}")
    return total

def point_pass(f):
    c = db.get_conn()
    rows = c.execute("SELECT store_id, plu FROM deals WHERE status IN ('active','paused_stock') AND last_ts >= ?", (db.now_ts() - 36 * 3600,)).fetchall()
    c.close()
    by = {}
    for r in rows: by.setdefault(r["store_id"], []).append(r["plu"])
    if not by:
        logger.info("[Runner] 08:00: нет PLU"); return
    for sid, pl in by.items():
        try:
            s = f.check_specific_plu(sid, pl)
            logger.info(f"[Runner] {sid}: найдено {s['found_in_catalog']}/{s['total']}, скидка {s['updated_with_discount']}, без {s['skipped_no_discount']}, пропало {s['missing_in_catalog']}")
        except Exception as e:
            logger.error(f"[Runner] {sid}: {e}")

def status_maintenance(f):
    now = db.now_ts()
    for s in db.stores_by_status("active"):
        if now - (s["last_seen_at"] or 0) > ACTIVE_NODATA_DAYS * 86400:
            if not f.ping_store(s["store_id"]):
                time.sleep(300)
                if not f.ping_store(s["store_id"]):
                    db.set_store_status(s["store_id"], "alarm", "system", None, "нет связи 2 дня + 2 пинга")
    for s in db.stores_by_status("expected"):
        if now - (s["last_ping"] or s["created_at"]) > EXPECTED_PING_DAYS * 86400:
            if not f.ping_store(s["store_id"]):
                time.sleep(300)
                if not f.ping_store(s["store_id"]):
                    db.set_store_status(s["store_id"], "alarm", "system", None, "ожидающий: нет ответа на пинг")
    for s in db.stores_by_status("alarm"):
        f.ping_store(s["store_id"])
        c = db.get_conn()
        n = c.execute("SELECT COUNT(*) c FROM store_status_history WHERE store_id=? AND to_status='alarm' AND ts>=?",
                      (s["store_id"], now - CHRONIC_DAYS * 86400)).fetchone()["c"]
        c.close()
        if n >= CHRONIC_COUNT and s["chronic_count"] < n:
            c = db.get_conn(); c.execute("UPDATE stores SET chronic_count=? WHERE store_id=?", (n, s["store_id"])); c.commit(); c.close()
            db.add_alert(f"🔁 {s['store_id']}: хронический будильник ({n} за 30д)", "warn", s["store_id"])

def run_tasks(f):
    t = tasks.next_task()
    if not t: return
    import json
    p = json.loads(t["payload_json"] or "{}")
    try:
        if t["task_type"] == "refresh":
            f.check_specific_plu(p.get("store_id", ""), p.get("plus", []))
        elif t["task_type"] == "add_store":
            f.scan_store(p.get("store_id", ""))
        elif t["task_type"] == "ping":
            okp = f.ping_store(p.get("store_id", ""))
            db.sset(f"ping:{p.get('store_id')}", "1" if okp else "0")
        tasks.finish(t["id"], True)
    except Exception as e:
        logger.error(f"[Runner] task {t['id']}: {e}"); tasks.finish(t["id"], False)

def cleanup_job():
    c = db.get_conn()
    cur = c.execute("DELETE FROM prices WHERE ts < ?", (db.now_ts() - CLEANUP_DAYS * 86400,))
    c.commit(); c.close()
    n = baselines.recompute_all()
    logger.info(f"[Runner] очистка: {cur.rowcount} записей, баз пересчитано {n}")

def backup_job():
    bdir = BASE_DIR / "backups"; bdir.mkdir(exist_ok=True)
    name = bdir / f"backup_{_now().strftime('%Y%m%d_%H%M')}.zip"
    with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db.DB_PATH, "5ka_data.db")
        for py in BASE_DIR.rglob("*.py"):
            if "venv" not in str(py) and "backups" not in str(py):
                z.write(py, str(py.relative_to(BASE_DIR)))
    sha = hashlib.sha256(name.read_bytes()).hexdigest()
    (bdir / (name.name + ".sha256")).write_text(sha)
    logger.info(f"[Runner] бэкап: {name.name} sha256={sha[:12]}")

def main():
    db.init_schema()
    scheduler.ensure_today_schedule()
    logger.info("=== 5ka-collector v2.1 запущен ===")
    bm = BrowserManager(); f = Fetcher(bm)
    last_cleanup = last_backup = last_maint = ""
    empty_streak = 0
    try:
        while True:
            now = _now(); hm = now.strftime("%H:%M"); day = now.strftime("%Y-%m-%d")
            scheduler.ensure_today_schedule()
            if hm >= CLEANUP_TIME and last_cleanup != day:
                cleanup_job(); last_cleanup = day
            if hm >= BACKUP_TIME and last_backup != day:
                backup_job(); last_backup = day
            if now.minute == 0 and last_maint != hm:
                try: status_maintenance(f)
                except Exception as e: logger.error(f"[Runner] maint: {e}")
                last_maint = hm
            run_tasks(f)
            if db.sget("call_barrier", "0") == "1":      # барьер массового прозвона
                time.sleep(5); continue
            if scheduler.is_sleep_window():
                if bm._is_alive: bm.stop()
                time.sleep(60); continue
            secs = scheduler.seconds_until_next_wave()
            if secs is None:
                time.sleep(60); continue
            if secs > 60:
                time.sleep(min(secs - 30, 300)); continue
            wave = scheduler.get_next_wave()
            if not wave:
                time.sleep(30); continue
            n = wave["wave_number"]
            logger.info(f"[Runner] === ВОЛНА {n} в {wave['actual_time']} ===")
            try:
                bm.ensure_ready()
                total = point_pass(f) if n == 2 else full_pass(f)
                if n != 2:
                    empty_streak = empty_streak + 1 if not total else 0
                    if empty_streak >= WATCHDOG_EMPTY:
                        db.add_alert("🛍 WATCHDOG: 3 пустых прохода парсера подряд!", "critical", critical=1)
                        empty_streak = 0
                cnt = notify.build_notifications()
                logger.info(f"[Runner] уведомлений поставлено: {cnt}")
            except Exception as e:
                logger.error(f"[Runner] волна {n}: {e}")
            scheduler.mark_wave_executed(n)
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("[Runner] Ctrl+C")
    finally:
        bm.stop(); logger.info("=== остановлен ===")

if __name__ == "__main__":
    main()
