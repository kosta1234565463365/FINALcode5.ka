# collector/runner.py v3.8 CANON — резолв ссылки через сохранённый _SPUID (HTTP), браузер только для обновления cookie
import time, logging, sys, json, gc, re, subprocess, urllib.request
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

def _now(): return datetime.now(MSK)

def _ram_mb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"): return int(line.split()[1]) // 1024
    return 0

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

def _refresh_session(bm, tries=2):
    for t in range(tries):
        try:
            bm.ensure_ready()
        except Exception as e:
            logger.warning(f"[Runner] session ensure_ready: {e}")
        if _has_spuid(bm):
            _save_spuid(bm); return True
        try:
            bm.page.goto(HOST, timeout=30000, wait_until="domcontentloaded")
        except Exception as e:
            logger.warning(f"[Runner] session goto: {e}")
        for _ in range(15):
            time.sleep(2)
            if _has_spuid(bm):
                _save_spuid(bm); return True
    return _has_spuid(bm)

def _geo_http(lon, lat):
    """Гео-запрос обычным HTTP с сохранённым cookie _SPUID — без живого браузера."""
    sp = db.sget("spuid", "")
    if not sp:
        return []
    urls = [geo.GEO_URL.format(lon=lon, lat=lat),
            "https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude=%s&latitude=%s" % (lon, lat)]
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={**geo.UA, "Cookie": f"_SPUID={sp}", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            st = _as_store_list(data)
            logger.info(f"[Runner] geo_http: stores={len(st)}")
            if st:
                return st
        except Exception as e:
            logger.warning(f"[Runner] geo_http: {e}")
    return []

def _norm_addr(s):
    s = (s or "").lower()
    s = re.sub(r"г\s*москва|москва|россия", "", s)
    s = re.sub(r"ул\.?|улица|д\.?|дом|к\.?|корпус|стр\.?|строение", "", s)
    s = re.sub(r"[^a-zа-я0-9]", "", s)
    return s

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

def _clean_addr(raw, url):
    txt = raw.replace(url, "") if url else raw
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    keep = [l for l in lines if not re.search(r"пятёрочк|пятерочк|супермаркет|яндекс|рейтинг|узнать|отзыв|http", l, re.I)]
    return ", ".join(keep[:2])

def _as_store_list(data):
    if isinstance(data, dict):
        if data.get("sap_code") or data.get("shop_address") or data.get("id"):
            return [data]
        data = (data.get("stores") or data.get("items") or data.get("data") or data.get("results") or [])
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []

def _geo_stores(f, bm, lon, lat):
    variants = [geo.GEO_URL.format(lon=lon, lat=lat),
                "https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude=%s&latitude=%s" % (lon, lat)]
    for attempt in range(2):
        if not _has_spuid(bm):
            _refresh_session(bm, tries=1)
        for u in variants:
            r = f._api(u)
            if not r:
                continue
            logger.info(f"[Runner] geo status={r.get('s')} body={str(r.get('t'))[:200]}")
            if r.get("s") != 200:
                continue
            try:
                data = json.loads(r.get("t") or "[]")
            except Exception:
                continue
            stores = _as_store_list(data)
            if stores:
                _save_spuid(bm); return stores
        time.sleep(2)
    return []

def resolve_store(f, bm, p):
    raw = p.get("url", "") or ""
    m = re.search(r"https?://[^\s<>\"']+", raw)
    url = m.group(0).rstrip(".,;)}]") if m else ""
    key = p.get("key", "")
    out = {"ok": False}
    link_addr = _clean_addr(raw, url)
    city = p.get("city") or "Москва"
    query = (city + ", " + link_addr) if link_addr and city not in link_addr else link_addr
    coords = geo.geocode(query)
    logger.info(f"[Runner] resolve {key}: link_addr={link_addr!r} nominatim={coords}")
    if coords is None and url:
        coords = geo.parse_coords(geo.fetch_html(url))
        logger.info(f"[Runner] resolve {key}: yandex-http={coords}")
    try:
        if coords:
            lon, lat = coords
            data = _geo_http(lon, lat)              # быстрый путь: HTTP + сохранённый cookie
            if not data:
                data = _geo_stores(f, bm, lon, lat)  # запасной: живой браузер
            logger.info(f"[Runner] resolve {key}: geo_stores={len(data)}")
            if data:
                s = data[0]
                sid = str(s.get("sap_code") or s.get("id") or s.get("store_id") or "")
                a = str(s.get("shop_address") or s.get("address") or s.get("name") or link_addr or "")
                slon = float(s.get("lon") or s.get("longitude") or lon)
                slat = float(s.get("lat") or s.get("latitude") or lat)
                cty = str(s.get("store_city") or s.get("city") or city)
                exact = bool(link_addr) and (_norm_addr(link_addr) == _norm_addr(a)
                                            or _norm_addr(link_addr) in _norm_addr(a)
                                            or _norm_addr(a) in _norm_addr(link_addr))
                if sid:
                    db.upsert_store(sid, str(s.get("sap_code") or sid), cty, a, slon, slat)
                    db.set_store_status(sid, "expected", "system", None, "добавлен по ссылке Яндекс.Карт")
                    out = {"ok": True, "store_id": sid, "address": a, "city": cty,
                           "exact": exact, "link_address": link_addr}
    except Exception as e:
        logger.error(f"[Runner] resolve {key}: {e}")
        out = {"ok": False, "error": str(e)[:120]}
    db.sset(f"resolve:{key}", json.dumps(out, ensure_ascii=False))
    logger.info(f"[Runner] resolve {key}: ok={out.get('ok')} exact={out.get('exact')}")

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
            before = _ram_mb(); bm.stop(); gc.collect(); bm.ensure_ready(); after = _ram_mb()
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
    logger.info("=== 5ka-collector v3.8 запущен ===")
    subprocess.run(["pkill", "-f", "camoufox"], capture_output=True)
    subprocess.run(["pkill", "-f", "firefox"], capture_output=True)
    time.sleep(2)
    bm = BrowserManager(); f = Fetcher(bm)
    if not scheduler.is_sleep_window():
        try:
            _refresh_session(bm, tries=2); logger.info("[Runner] браузер прогрет при старте")
        except Exception as e:
            logger.error(f"[Runner] стартовый прогрев: {e}")
    else:
        logger.info("[Runner] ночь: браузер не стартуем (экономия RAM)")
    last_cleanup = last_backup = last_maint = last_keepalive = ""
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
            if not scheduler.is_sleep_window() and now.minute % 10 == 0 and last_keepalive != hm:
                last_keepalive = hm
                if bm._is_alive:
                    if not _has_spuid(bm): _refresh_session(bm, tries=1)
                    else: _save_spuid(bm)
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
                bm.ensure_ready(); _save_spuid(bm)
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
