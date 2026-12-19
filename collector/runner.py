# collector/runner.py v4.4 CANON — изоляция сетей: X5-коллектор трогает только pyaterochka
import time, logging, sys, json, gc, re, subprocess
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
HOST = "https://5ka.ru/"
NET = "pyaterochka"


def _now(): return datetime.now(MSK)


def _ram_mb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return 0


def _x5(rows):
    """Оставить только точки Пятёрочки (сеть может быть пустой у старых записей)."""
    out = []
    for r in rows:
        d = dict(r)
        net = (d.get("network") or NET).lower()
        if net == NET and not str(d.get("store_id", "")).startswith("OSM"):
            out.append(d)
    return out


def _save_spuid(bm):
    try:
        for c in bm.page.context.cookies():
            if c.get("name") == "_SPUID":
                db.sset("spuid", c["value"]); return True
    except Exception:
        pass
    return False


def _has_spuid(bm):
    try:
        return any(c.get("name") == "_SPUID" for c in bm.page.context.cookies())
    except Exception:
        return False


def _refresh_session(bm, tries=3):
    for t in range(tries):
        try:
            bm.ensure_ready()
        except Exception as e:
            logger.warning(f"[Runner] session ensure_ready: {e}")
        if _has_spuid(bm):
            _save_spuid(bm); return True
        try:
            bm.page.goto(HOST, timeout=60000, wait_until="domcontentloaded")
        except Exception as e:
            logger.warning(f"[Runner] session goto: {e}")
        for _ in range(30):
            time.sleep(2)
            if _has_spuid(bm):
                _save_spuid(bm)
                logger.info(f"[Runner] session: _SPUID получен (попытка {t})")
                return True
        logger.warning(f"[Runner] session: _SPUID нет, перезапуск браузера (попытка {t})")
        try:
            bm.stop()
        except Exception:
            pass
        time.sleep(5)
    return _has_spuid(bm)


def full_stores():
    c = db.get_conn()
    rows = c.execute("""SELECT DISTINCT s.store_id, s.address, s.network FROM stores s
        WHERE s.network=? AND s.store_id NOT LIKE 'OSM%' AND (s.status='active' OR s.store_id IN (
            SELECT us.store_id FROM user_stores us JOIN users u ON u.user_id=us.user_id
            WHERE u.active_until > ?))""", (NET, db.now_ts())).fetchall()
    c.close()
    if not rows:
        rows = _x5(db.stores_by_status("active") + db.stores_by_status("expected"))
        return [(r["store_id"], r["address"]) for r in rows]
    return [(r["store_id"], r["address"]) for r in _x5(rows)]


def full_pass(f, bm):
    stores = full_stores()
    # ротация X5: подписанные каждую волну + N остальных по кругу (бюджет запросов)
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
            per = max(1, int(db.sget("rot_per_wave", "300") or 300))
            take = pool[:per]
            _c = db.get_conn()
            _c.execute("UPDATE stores SET last_ping=? WHERE store_id IN (%s)"
                       % ",".join("?" * len(take)), (db.now_ts(), *take))
            _c.commit(); _c.close()
            stores = list(stores) + [(x, "") for x in take]
            logger.info(f"[Runner] ротация X5: +{len(take)} из очереди {len(pool)}")
    except Exception as e:
        logger.warning(f"[Runner] ротация X5: {e}")
    if not stores:
        logger.warning("[Runner] нет магазинов Пятёрочки"); return 0
    logger.info(f"[Runner] магазинов в круге: {len(stores)} (только {NET})")
    total = 0
    for sid, addr in stores:
        try:
            n, ok = f.scan_store(sid); total += n
            logger.info(f"[Runner] {sid}: {n} (ok={ok})")
            if not n and not _has_spuid(bm):
                logger.warning(f"[Runner] {sid}: пусто, восстанавливаю сессию...")
                if _refresh_session(bm, tries=2):
                    n2, ok2 = f.scan_store(sid)
                    logger.info(f"[Runner] {sid}: ретрай {n2} (ok={ok2})")
                    total += n2
        except Exception as e:
            logger.error(f"[Runner] {sid}: {e}")
    return total


def point_pass(f):
    c = db.get_conn()
    rows = c.execute("""SELECT d.store_id, d.plu FROM deals d
        JOIN stores s ON s.store_id=d.store_id
        WHERE s.network=? AND d.status IN ('active','paused_stock') AND d.last_ts >= ?""",
                     (NET, db.now_ts() - 36 * 3600)).fetchall()
    c.close()
    by = {}
    for r in rows:
        by.setdefault(r["store_id"], []).append(r["plu"])
    if not by:
        logger.info("[Runner] 08:00: нет PLU"); return
    for sid, pl in by.items():
        try:
            s = f.check_specific_plu(sid, pl)
            logger.info(f"[Runner] {sid}: найдено {s['found_in_catalog']}/{s['total']}")
        except Exception as e:
            logger.error(f"[Runner] {sid}: {e}")


def _as_store_list(data):
    return geo.as_store_list(data)


def _geo_stores(f, bm, lon, lat):
    variants = [geo.GEO_URL.format(lon=lon, lat=lat),
                "https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude=%s&latitude=%s" % (lon, lat)]
    for attempt in range(3):
        if not _has_spuid(bm):
            _refresh_session(bm, tries=1)
        for u in variants:
            r = f._api(u)
            if not r:
                logger.warning(f"[Runner] geo: нет ответа (попытка {attempt})")
                continue
            logger.info(f"[Runner] geo status={r.get('s')} body={str(r.get('t'))[:200]}")
            if r.get("s") != 200:
                break
            try:
                t = r.get("t")
                data = json.loads(t or "[]") if isinstance(t, str) else (t or [])
            except Exception as e:
                logger.warning(f"[Runner] geo parse error: {e}")
                break
            stores = _as_store_list(data)
            if stores:
                _save_spuid(bm); return stores
        time.sleep(2)
    return []


def discover_pending(f, bm):
    c = db.get_conn()
    rows = c.execute("SELECT k, v FROM settings WHERE k LIKE 'discover:%'").fetchall()
    c.close()
    for r in rows:
        sid = r["k"].split(":", 1)[1]
        addr = r["v"] or ""
        coords = geo.geocode("Москва, " + addr)
        if not coords:
            continue
        data = geo.geo_http(coords[0], coords[1], db.sget("spuid", "")) or _geo_stores(f, bm, coords[0], coords[1])
        if not data:
            continue
        s = data[0]
        real = str(s.get("sap_code") or s.get("id") or s.get("store_id") or "")
        if not real:
            continue
        a = str(s.get("shop_address") or s.get("address") or addr)
        slon = float(s.get("lon") or s.get("longitude") or coords[0])
        slat = float(s.get("lat") or s.get("latitude") or coords[1])
        cty = str(s.get("store_city") or s.get("city") or "Москва")
        db.upsert_store(real, real, cty, a, slon, slat, network=NET)
        db.set_store_status(real, "expected", "system", None, "активирован по ссылке")
        c = db.get_conn()
        c.execute("DELETE FROM stores WHERE store_id=?", (sid,))
        c.execute("DELETE FROM settings WHERE k=?", (r["k"],))
        c.commit(); c.close()
        db.add_alert(f"🏪 Магазин по ссылке активирован: {real} ({a})", "info", real)
        logger.info(f"[Runner] discover {sid} -> {real}")


def status_maintenance(f):
    now = db.now_ts()
    for s in _x5(db.stores_by_status("active")):
        if now - (s["last_seen_at"] or 0) > ACTIVE_NODATA_DAYS * 86400:
            if not f.ping_store(s["store_id"]):
                time.sleep(300)
                if not f.ping_store(s["store_id"]):
                    db.set_store_status(s["store_id"], "alarm", "system", None, "нет связи 2 дня + 2 пинга")
    for s in _x5(db.stores_by_status("expected")):
        if now - (s["last_ping"] or s["created_at"]) > EXPECTED_PING_DAYS * 86400:
            if not f.ping_store(s["store_id"]):
                time.sleep(300)
                if not f.ping_store(s["store_id"]):
                    db.set_store_status(s["store_id"], "alarm", "system", None, "ожидающий: нет ответа на пинг")
    for s in _x5(db.stores_by_status("alarm")):
        if f.ping_store(s["store_id"]):
            back = s["prev_status"] if s["prev_status"] in ("active", "expected") else "expected"
            db.set_store_status(s["store_id"], back, "system", None, "пинг успешен — alarm снят")
            continue
        c = db.get_conn()
        n = c.execute("""SELECT COUNT(*) c FROM store_status_history
            WHERE store_id=? AND to_status='alarm' AND ts>=?""",
                      (s["store_id"], now - CHRONIC_DAYS * 86400)).fetchone()["c"]
        c.close()
        if n >= CHRONIC_COUNT and s["chronic_count"] < n:
            c = db.get_conn()
            c.execute("UPDATE stores SET chronic_count=? WHERE store_id=?", (n, s["store_id"]))
            c.commit(); c.close()
            db.add_alert(f"🔁 {s['store_id']}: хронический будильник ({n} за 30д)", "warn", s["store_id"])


def run_tasks(f, bm):
    t = tasks.next_task()
    if not t:
        return
    p = json.loads(t["payload_json"] or "{}")
    try:
        if t["task_type"] == "refresh":
            f.check_specific_plu(p.get("store_id", ""), p.get("plus", []))
        elif t["task_type"] == "add_store":
            f.scan_store(p.get("store_id", ""))
        elif t["task_type"] == "ping":
            okp = f.ping_store(p.get("store_id", ""))
            db.sset(f"ping:{p.get('store_id')}", "1" if okp else "0")
        elif t["task_type"] == "wave_now":
            full_pass(f, bm); notify.build_notifications()
        elif t["task_type"] == "ram_clean":
            before = _ram_mb(); bm.stop(); gc.collect(); bm.ensure_ready(); after = _ram_mb()
            db.sset("ram_clean_result", str(max(0, after - before)))
        elif t["task_type"] == "mass_call":
            city = p.get("city", ""); pct = p.get("pct", 30)
            stores = [s for s in _x5(db.stores_by_status("active") + db.stores_by_status("expected"))
                      if s["city"] == city]
            total = len(stores) or 1
            data = []; start = time.monotonic()
            for i, s in enumerate(stores):
                f.scan_store(s["store_id"])
                c2 = db.get_conn()
                rows = c2.execute("SELECT plu, price, discount_pct FROM deals WHERE store_id=? AND status='active'",
                                  (s["store_id"],)).fetchall()
                c2.close()
                for r in rows:
                    if r["discount_pct"] >= pct:
                        data.append({"store": s["store_id"], "addr": s["address"],
                                     "plu": r["plu"], "pct": r["discount_pct"]})
                done = i + 1; el = time.monotonic() - start
                db.sset(f"call_progress:{city}", json.dumps({
                    "pct": int(done * 100 / total), "eta": int(el / done * (total - done)),
                    "done": done, "total": total, "status": "run"}))
                time.sleep(CALL_TAIL_S)
            db.sset(f"call_data:{city}", json.dumps(data))
            db.sset(f"call_progress:{city}", json.dumps({
                "pct": 100, "eta": 0, "done": total, "total": total, "status": "done"}))
            tasks.barrier_off()
        tasks.finish(t["id"], True)
    except Exception as e:
        logger.error(f"[Runner] task {t['id']}: {e}"); tasks.finish(t["id"], False)


def cleanup_job():
    """Чистка и базлайны ТОЛЬКО по Пятёрочке. История Магнита не трогается."""
    cutoff = db.now_ts() - CLEANUP_DAYS * 86400
    c = db.get_conn()
    cur = c.execute("""DELETE FROM prices WHERE ts < ? AND store_id IN
                       (SELECT store_id FROM stores WHERE network=?)""", (cutoff, NET))
    removed = cur.rowcount
    c.commit()
    rows = c.execute("""SELECT p.store_id, p.plu, p.regular, p.price, p.promo_type
        FROM prices p JOIN stores s ON s.store_id=p.store_id
        WHERE s.network=? AND p.ts=(SELECT MAX(ts) FROM prices x
            WHERE x.store_id=p.store_id AND x.plu=p.plu) LIMIT 5000""", (NET,)).fetchall()
    c.close()
    n = 0
    for r in rows:
        try:
            baselines.compute(r["store_id"], r["plu"], r["regular"], r["price"], r["promo_type"] or "")
            n += 1
        except Exception as e:
            logger.warning(f"[Runner] baseline {r['store_id']}/{r['plu']}: {e}")
    logger.info(f"[Runner] очистка {NET}: {removed} записей, баз пересчитано {n}")


def main():
    db.init_schema()
    scheduler.ensure_today_schedule()
    logger.info("=== 5ka-collector v4.4 запущен (изоляция сетей) ===")
    subprocess.run(["pkill", "-f", "camoufox"], capture_output=True)
    subprocess.run(["pkill", "-f", "firefox"], capture_output=True)
    time.sleep(2)
    bm = BrowserManager(); f = Fetcher(bm)
    if not scheduler.is_sleep_window():
        try:
            _refresh_session(bm, tries=3); logger.info("[Runner] браузер прогрет при старте")
        except Exception as e:
            logger.error(f"[Runner] стартовый прогрев: {e}")
    else:
        logger.info("[Runner] ночь: браузер не стартуем (экономия RAM)")

    last_cleanup = last_backup = last_maint = last_keepalive = last_discover = ""
    empty_streak = 0
    try:
        while True:
            now = _now(); hm = now.strftime("%H:%M"); day = now.strftime("%Y-%m-%d")
            scheduler.ensure_today_schedule()
            if hm >= CLEANUP_TIME and last_cleanup != day:
                cleanup_job(); last_cleanup = day
            if hm >= BACKUP_TIME and last_backup != day:
                try:
                    bkp.run_backup()
                except Exception as e:
                    logger.error(f"[Runner] backup: {e}")
                last_backup = day
            if now.minute == 0 and last_maint != hm:
                try:
                    status_maintenance(f)
                except Exception as e:
                    logger.error(f"[Runner] maint: {e}")
                last_maint = hm
            if not scheduler.is_sleep_window():
                if now.minute % 10 == 0 and last_keepalive != hm:
                    last_keepalive = hm
                    if bm._is_alive:
                        if not _has_spuid(bm):
                            _refresh_session(bm, tries=1)
                        else:
                            _save_spuid(bm)
                if now.minute % 10 == 5 and last_discover != hm:
                    last_discover = hm
                    try:
                        discover_pending(f, bm)
                    except Exception as e:
                        logger.error(f"[Runner] discover: {e}")
            run_tasks(f, bm)
            if db.kill_switch():
                time.sleep(5); continue
            if db.sget("parser_pause", "0") == "1":
                time.sleep(10); continue
            if db.sget("call_barrier", "0") == "1":
                time.sleep(5); continue
            if scheduler.is_sleep_window():
                if bm._is_alive:
                    bm.stop()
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
            logger.info(f"[Runner] === ОБХОД {n} в {wave['actual_time']} ===")
            try:
                if not _has_spuid(bm):
                    logger.warning(f"[Runner] волна {n}: нет сессии, восстанавливаю...")
                    _refresh_session(bm, tries=2)
                bm.ensure_ready()
                total = point_pass(f) if n == 2 else full_pass(f, bm)
                if n != 2:
                    if total:
                        empty_streak = 0
                    elif not f._blocked():
                        # пустая волна во время кулдауна сети — не вина парсера
                        empty_streak += 1
                        if empty_streak >= WATCHDOG_EMPTY:
                            db.add_alert("🛍 WATCHDOG: 3 пустых прохода парсера подряд!", "warn",
                                         repeat_group="watchdog_empty_pass")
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
