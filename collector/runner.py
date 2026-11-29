# collector/runner.py v2.4 CANON — волны, задачи (+resolve_store v2), барьер, статусы, обслуживание
import time, logging, sys, json, gc
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db, tasks, notify
from core.config import (MSK, CLEANUP_TIME, CLEANUP_DAYS, BACKUP_TIME, WATCHDOG_EMPTY,
                         ACTIVE_NODATA_DAYS, EXPECTED_PING_DAYS, CHRONIC_COUNT, CHRONIC_DAYS, CALL_TAIL_S)
from collector.browser import BrowserManager
from collector.fetcher import Fetcher
from collector import scheduler, baselines
from scripts import backup as bkp
from utils import geo

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("runner")

def _now(): return datetime.now(MSK)

def _ram_mb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"): return int(line.split()[1]) // 1024
    return 0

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
            logger.info(f"[Runner] {sid}: найдено {s['found_in_catalog']}/{s['total']}")
        except Exception as e:
            logger.error(f"[Runner] {sid}: {e}")

def resolve_store(f, bm, p):
    key = p.get("key", "")
    url = geo.extract_url(p.get("url", ""))
    out = {"ok": False}
    if not url:
        out = {"ok": False, "error": "no url in message"}
        db.sset(f"resolve:{key}", json.dumps(out, ensure_ascii=False))
        logger.info(f"[Runner] resolve {key}: no url")
        return
    try:
        bm.ensure_ready()
        page = bm.page
        page.goto(url, timeout=45000, wait_until="domcontentloaded")
        time.sleep(3)
        html = page.content()
        coords = geo.parse_coords(html) or geo.parse_ll(page.url)
        if not coords:
            try:
                page.goto(url, timeout=45000, wait_until="networkidle")
                html = page.content()
                coords = geo.parse_coords(html) or geo.parse_ll(page.url)
            except Exception:
                pass
        logger.info(f"[Runner] resolve {key}: url={url[:60]} coords={coords} html={len(html)}")
        if coords:
            lon, lat = coords
            page.goto("https://5d." + "5ka.ru/", timeout=45000, wait_until="domcontentloaded")
            time.sleep(3)
            r = f._api(geo.GEO_URL.format(lon=lon, lat=lat))
            if r and r.get("s") == 200:
                data = json.loads(r.get("t") or "[]")
                if isinstance(data, dict): data = data.get("stores") or data.get("items") or []
                if data:
                    s = data[0]
                    sid = str(s.get("id") or s.get("store_id") or s.get("sap_code") or "")
                    addr = str(s.get("address") or s.get("name") or "")
                    slon = float(s.get("lon") or s.get("longitude") or lon)
                    slat = float(s.get("lat") or s.get("latitude") or lat)
                    city = str(s.get("city") or "Москва")
                    if sid:
                        db.upsert_store(sid, str(s.get("sap_code") or sid), city, addr, slon, slat)
                        db.set_store_status(sid, "expected", "system", None, "добавлен по ссылке Яндекс.Карт")
                        out = {"ok": True, "store_id": sid, "address": addr, "city": city}
                else:
                    out = {"ok": False, "error": "geo empty", "coords": coords}
            else:
                out = {"ok": False, "error": f"geo http {r.get('s') if r else None}", "coords": coords}
        else:
            out = {"ok": False, "error": "no coords", "html_len": len(html)}
    except Exception as e:
        logger.error(f"[Runner] resolve {key}: {e}")
        out = {"ok": False, "error": str(e)[:120]}
    db.sset(f"resolve:{key}", json.dumps(out, ensure_ascii=False))
    logger.info(f"[Runner] resolve {key}: {out.get('ok')} {out.get('error','')}")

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

def run_tasks(f, bm):
    t = tasks.next_task()
    if not t: return
    p = json.loads(t["payload_json"] or "{}")
    try:
        if t["task_type"] == "refresh":
            f.check_specific_plu(p.get("store_id", ""), p.get("plus", []))
        elif t["task_type"] == "add_store":
            f.scan_store(p.get("store_id", ""))
        elif t["task_type"] == "ping":
            okp = f.ping_store(p.get("store_id", ""))
            db.sset(f"ping:{p.get('store_id')}", "1" if okp else "0")
        elif t["task_type"] == "resolve_store":
            resolve_store(f, bm, p)
        elif t["task_type"] == "wave_now":
            full_pass(f); notify.build_notifications()
        elif t["task_type"] == "ram_clean":
            before = _ram_mb(); bm.stop(); gc.collect(); after = _ram_mb()
            db.sset("ram_clean_result", str(max(0, after - before)))
        elif t["task_type"] == "mass_call":
            city = p.get("city", ""); pct = p.get("pct", 30)
            stores = [s for s in db.stores_by_status("active") + db.stores_by_status("expected") if s["city"] == city]
            total = len(stores) or 1
            data = []; start = time.monotonic()
            for i, s in enumerate(stores):
                f.scan_store(s["store_id"])
                c2 = db.get_conn()
                rows = c2.execute("SELECT plu, price, discount_pct FROM deals WHERE store_id=? AND status='active'", (s["store_id"],)).fetchall()
                c2.close()
                for r in rows:
                    if r["discount_pct"] >= pct:
                        data.append({"store": s["store_id"], "addr": s["address"], "plu": r["plu"], "pct": r["discount_pct"]})
                done = i + 1; el = time.monotonic() - start
                db.sset(f"call_progress:{city}", json.dumps({"pct": int(done * 100 / total), "eta": int(el / done * (total - done)),
                                                             "done": done, "total": total, "status": "run"}))
            time.sleep(CALL_TAIL_S)
            db.sset(f"call_data:{city}", json.dumps(data))
            db.sset(f"call_progress:{city}", json.dumps({"pct": 100, "eta": 0, "done": total, "total": total, "status": "done"}))
            tasks.barrier_off()
        tasks.finish(t["id"], True)
    except Exception as e:
        logger.error(f"[Runner] task {t['id']}: {e}"); tasks.finish(t["id"], False)

def cleanup_job():
    c = db.get_conn()
    cur = c.execute("DELETE FROM prices WHERE ts < ?", (db.now_ts() - CLEANUP_DAYS * 86400,))
    c.commit(); c.close()
    n = baselines.recompute_all()
    logger.info(f"[Runner] очистка: {cur.rowcount} записей, баз пересчитано {n}")

def main():
    db.init_schema()
    scheduler.ensure_today_schedule()
    logger.info("=== 5ka-collector v2.4 запущен ===")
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
                try: bkp.run_backup()
                except Exception as e: logger.error(f"[Runner] backup: {e}")
                last_backup = day
            if now.minute == 0 and last_maint != hm:
                try: status_maintenance(f)
                except Exception as e: logger.error(f"[Runner] maint: {e}")
                last_maint = hm
            run_tasks(f, bm)
            if db.kill_switch():
                time.sleep(5); continue
            if db.sget("parser_pause", "0") == "1":
                time.sleep(10); continue
            if db.sget("call_barrier", "0") == "1":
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
