# collector/fetcher.py v3.9 CANON
# Ядро: Camoufox fetch(credentials:include), include_restrict, limit=100 offset+=len, паузы 1.5-2.5.
# v3.3: окно<=1000, 400/404 без ретраев, экспоненциальная пауза.
# v3.6: без перезапусков; челлендж 45с -> пауза 30мин; 2 NetworkError -> пауза 15мин.
# v3.7: передышка 25-35с после каждых 6 запросов; браузер не рвём внутри сбора.
# v3.8: суточное наблюдение БЕЗ акции (source='base') мимо дедупа -> stable_7d ожил.
# v3.9: адаптивная пауза 15м→1ч→3ч→6ч при повторных отказах, сброс по успеху.
#       Счётчик в settings — переживает перезапуск службы.
import json, time, random, logging
from datetime import datetime
from typing import List, Dict, Optional, Tuple, Any

from core import db
from core.config import (PAGE_LIMIT, PAUSE_MIN, PAUSE_MAX, RETRIES, RETRY_PAUSE,
                         HIDDEN_DROP_PCT, MSK)
from collector.browser import BrowserManager
from collector import baselines

logger = logging.getLogger(__name__)
HOST = "https://5d." + "5ka.ru"
MAX_WINDOW = 1000
BREATH_EVERY = 6
BACKOFF = (900, 3600, 10800, 21600)   # 15м, 1ч, 3ч, 6ч
STREAK_KEY = "x5_fail_streak"


def _day_start() -> int:
    n = datetime.now(MSK)
    return int(datetime(n.year, n.month, n.day, tzinfo=MSK).timestamp())


class Fetcher:
    def __init__(self, browser: BrowserManager, watchdog=None):
        self.browser = browser
        self.watchdog = watchdog
        self._modes = {}
        self._blocked_until = 0.0
        self._req = 0
        self._base_obs = 0
        self._base_plus = set()
        self._js = ('async (u) => { try { const r = await fetch(u, {credentials: "include"}); '
                    'return {s: r.status, t: await r.text()}; } catch(e) { return {s:0, t:String(e)}; } }')

    def _blocked(self) -> bool:
        return time.time() < self._blocked_until

    def _streak(self) -> int:
        try:
            return int(db.sget(STREAK_KEY, "0") or 0)
        except Exception:
            return 0

    def _streak_set(self, n: int) -> None:
        try:
            db.sset(STREAK_KEY, str(n))
        except Exception:
            pass

    def _cool_reset(self) -> None:
        n = self._streak()
        if n:
            logger.info(f"[Fetcher] успех после {n} отказов подряд — счётчик сброшен")
            self._streak_set(0)

    def _cool(self, seconds: int, why: str):
        """Адаптивная пауза: чем дольше нас режут, тем дольше отдыхаем.
        Даёт IP реальные часы покоя вместо долбёжки каждые 15 минут."""
        streak = self._streak()
        wait = max(seconds, BACKOFF[min(streak, len(BACKOFF) - 1)])
        self._streak_set(streak + 1)
        self._blocked_until = time.time() + wait
        logger.warning(f"[Fetcher] {why} — пауза {wait // 60} мин "
                       f"(отказов подряд: {streak + 1}), запросы не шлём")
        try:
            self.browser.stop()
        except Exception:
            pass

    def _challenge_active(self) -> bool:
        try:
            return "back_location" in (self.browser.page.url or "")
        except Exception:
            return False

    def _wait_challenge(self, timeout: int = 45) -> None:
        if self._blocked() or not self._challenge_active():
            return
        logger.info("[Fetcher] челлендж — ждём 45с без запросов")
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(5)
            if not self._challenge_active():
                logger.info("[Fetcher] челлендж завершён — продолжаем")
                return
        self._cool(1800, "челлендж не ушёл")

    def _api(self, url: str, retries: int = RETRIES) -> Optional[Dict]:
        delay = RETRY_PAUSE
        net_fails = 0
        for i in range(retries):
            if self._blocked():
                return None
            self._wait_challenge()
            if self._blocked():
                return None
            try:
                r = self.browser.page.evaluate(self._js, url)
                s = r.get("s") if r else None
                if s == 200:
                    self._cool_reset()
                    return r
                if s in (400, 404):
                    logger.warning(f"[Fetcher] HTTP {s} (без ретрая) | {url[:95]} | {str(r.get('t'))[:90]}")
                    return None
                if s == 0:
                    net_fails += 1
                if r:
                    logger.warning(f"[Fetcher] HTTP {s} | {url[:95]} | {str(r.get('t'))[:90]}")
                else:
                    logger.warning(f"[Fetcher] нет ответа | {url[:95]}")
                if net_fails >= 2:
                    self._cool(900, "сеть режет запросы")
                    return None
            except Exception as e:
                logger.warning(f"[Fetcher] api: {e}")
            time.sleep(delay)
            delay = min(delay * 3, 45)
        return None

    def _safe_json(self, text: str, ctx: str = "") -> Any:
        if not text: return None
        try: return json.loads(text)
        except json.JSONDecodeError as e:
            logger.warning(f"[Fetcher] JSON {ctx}: {e}"); return None

    def _pause(self):
        time.sleep(random.uniform(PAUSE_MIN, PAUSE_MAX))
        self._req += 1
        if self._req % BREATH_EVERY == 0:
            extra = random.uniform(25, 35)
            logger.info(f"[Fetcher] передышка {extra:.0f}с после {self._req} запросов")
            time.sleep(extra)

    def _cats_url(self, store_id, mode):
        return f"{HOST}/api/catalog/v2/stores/{store_id}/categories?mode={mode}&include_restrict=true"

    def get_categories_raw(self, store_id) -> Tuple[bool, List[Dict]]:
        if self._blocked():
            return False, []
        mode = self._modes.get(store_id, "store")
        r = self._api(self._cats_url(store_id, mode))
        if not r:
            return False, []
        data = self._safe_json(r.get("t", ""), f"cats/{store_id}")
        cats = data if isinstance(data, list) else []
        if cats:
            return True, cats
        if mode == "store":
            r2 = self._api(self._cats_url(store_id, "delivery"), retries=1)
            if r2:
                d2 = self._safe_json(r2.get("t", ""), f"cats-delivery/{store_id}")
                if isinstance(d2, list) and d2:
                    self._modes[store_id] = "delivery"
                    logger.info(f"[Fetcher] {store_id}: режим delivery ({len(d2)} категорий)")
                    return True, d2
        return True, []

    def get_categories(self, store_id) -> List[Dict]:
        return self.get_categories_raw(store_id)[1]

    def get_products(self, store_id, cat_id) -> List[Dict]:
        out, offset = [], 0
        mode = self._modes.get(store_id, "store")
        while offset + PAGE_LIMIT <= MAX_WINDOW:
            if self._blocked():
                break
            url = (f"{HOST}/api/catalog/v2/stores/{store_id}/categories/{cat_id}/products"
                   f"?mode={mode}&include_restrict=true&limit={PAGE_LIMIT}&offset={offset}")
            r = self._api(url)
            if not r: break
            data = self._safe_json(r.get("t", ""), f"prods/{store_id}/{cat_id}")
            if not isinstance(data, dict): break
            prods = data.get("products", [])
            if not prods: break
            out.extend(prods)
            if len(prods) < PAGE_LIMIT: break
            offset += len(prods)
            self._pause()
        return out

    def _img(self, item) -> str:
        imgs = item.get("image_links") or {}
        if isinstance(imgs, dict):
            for k in ("normal", "small", "big"):
                v = imgs.get(k)
                if isinstance(v, list) and v: return str(v[0])
                if isinstance(v, str) and v: return v
        return str(item.get("image_url") or "")

    def get_baseline(self, store_id, plu, cur_reg) -> Tuple[float, str]:
        return baselines.value(store_id, plu, cur_reg)

    def _observe_base(self, store_id, plu, name, reg, stock, cat_name, item) -> bool:
        """Одна строка в сутки на пару, regular==price, source='base'. Мимо дедупа record_price."""
        try:
            c = db.get_conn()
            dup = c.execute("""SELECT id FROM prices
                WHERE store_id=? AND plu=? AND source='base' AND ts>=? LIMIT 1""",
                            (store_id, plu, _day_start())).fetchone()
            if dup:
                c.close(); return False
            n = db.now_ts()
            c.execute("""INSERT INTO products (plu,name,category_name,img_url,first_seen_at,last_seen_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(plu) DO UPDATE SET
                name=excluded.name,
                category_name=COALESCE(NULLIF(excluded.category_name,''),products.category_name),
                img_url=COALESCE(NULLIF(excluded.img_url,''),products.img_url),
                last_seen_at=excluded.last_seen_at""",
                      (plu, name, cat_name, self._img(item), n, n))
            c.execute("""INSERT INTO prices
                (store_id,plu,regular,price,discount_pct,stock,source,promo_type,ts)
                VALUES(?,?,?,?,?,?,?,'',?)""",
                      (store_id, plu, reg, reg, 0, stock, "base", n))
            c.commit(); c.close()
            self._base_obs += 1
            self._base_plus.add(plu)
            return True
        except Exception as e:
            logger.warning(f"[Fetcher] base {store_id}/{plu}: {str(e)[:80]}")
            return False

    def _flush_baselines(self, store_id):
        n = 0
        for plu in list(self._base_plus):
            try:
                r = db.last_price(store_id, plu)
                if r:
                    baselines.compute(store_id, plu, r["regular"], r["price"], r["promo_type"] or "")
                    n += 1
            except Exception as e:
                logger.warning(f"[Fetcher] baseline {store_id}/{plu}: {str(e)[:70]}")
        self._base_plus.clear()
        return n

    def _process(self, store_id, item, cat_name) -> bool:
        plu = str(item.get("plu") or item.get("id") or "")
        if not plu: return False
        name = str(item.get("name") or "")
        prices = item.get("prices") or {}
        reg = float(prices.get("regular") or prices.get("price") or 0)
        price = float(prices.get("discount") or prices.get("price") or reg)
        stock = float(item.get("stock_limit") or item.get("stock") or 0)
        promo = str(item.get("promo_type") or "")
        if reg <= 0: return False
        has_promo = price < reg
        if not has_promo:
            self._observe_base(store_id, plu, name, reg, stock, cat_name, item)
        if stock <= 0: return False
        base, _m = baselines.compute(store_id, plu, reg, price, promo)
        hidden = (not has_promo) and base > 0 and price <= base * (1 - HIDDEN_DROP_PCT / 100)
        if not has_promo and not hidden: return False
        # скрытый обвал: честная регулярная = база; разоблачение наценки делает notify
        record_reg = base if hidden else reg
        db.record_price(store_id=store_id, plu=plu, name=name, regular=record_reg,
                        price=price, stock=stock, source="api", category_name=cat_name,
                        img_url=self._img(item), promo_type=promo)
        return True

    def ping_store(self, store_id) -> bool:
        ok, cats = self.get_categories_raw(store_id)
        if ok:
            c = db.get_conn()
            c.execute("UPDATE stores SET last_ping=? WHERE store_id=?", (db.now_ts(), store_id))
            c.commit(); c.close()
        return ok and bool(cats)

    def scan_store(self, store_id) -> Tuple[int, bool]:
        if self._blocked():
            return 0, False
        http_ok, cats = self.get_categories_raw(store_id)
        if not http_ok:
            return 0, False
        if not cats:
            db.set_store_status(store_id, "broken", "system", None, "пустой каталог при HTTP 200")
            db.add_alert(f"💥 {store_id}: пустой каталог при 200 OK", "warn", store_id)
            return 0, True
        total, bad = 0, 0
        self._base_obs = 0
        for c in cats:
            if self._blocked():
                break
            cid = str(c.get("id") or ""); cname = str(c.get("name") or "")
            if not cid: continue
            prods = self.get_products(store_id, cid)
            for it in prods:
                pr = it.get("prices") or {}
                rg = float(pr.get("regular") or pr.get("price") or 0)
                pc = float(pr.get("discount") or pr.get("price") or rg)
                if rg <= 0 or pc <= 0: bad += 1
                self._process(store_id, it, cname)
            total += len(prods)
            self._pause()
        nb = self._flush_baselines(store_id)
        if self._base_obs or nb:
            logger.info(f"[Fetcher] {store_id}: наблюдений без акции +{self._base_obs}, баз пересчитано {nb}")
        if total > 0 and bad / total > 0.5:
            db.set_store_status(store_id, "broken", "system", None, "массово битые цены")
            db.add_alert(f"💥 {store_id}: >50% битых цен", "warn", store_id)
            return total, True
        db.bump_empty_streak(store_id, reset=True)
        return total, True

    def check_specific_plu(self, store_id, plu_list) -> Dict[str, int]:
        stats = {"total": len(plu_list), "found_in_catalog": 0,
                 "updated_with_discount": 0, "skipped_no_discount": 0, "missing_in_catalog": 0}
        if not plu_list: return stats
        http_ok, cats = self.get_categories_raw(store_id)
        if not http_ok or not cats:
            stats["missing_in_catalog"] = len(plu_list); return stats
        want = set(plu_list)
        for c in cats:
            if not want or self._blocked(): break
            cid = str(c.get("id") or ""); cname = str(c.get("name") or "")
            if not cid: continue
            for it in self.get_products(store_id, cid):
                plu = str(it.get("plu") or "")
                if plu in want:
                    want.discard(plu); stats["found_in_catalog"] += 1
                    if self._process(store_id, it, cname): stats["updated_with_discount"] += 1
                    else: stats["skipped_no_discount"] += 1
            self._pause()
        stats["missing_in_catalog"] = len(want)
        return stats

    def run_cycle(self, store_ids) -> Dict[str, int]:
        res = {}
        for sid in store_ids:
            if self.browser.is_sleep_time() or self._blocked():
                self.browser.stop(); break
            try:
                n, ok = self.scan_store(sid); res[sid] = n
            except Exception as e:
                logger.error(f"[Fetcher] {sid}: {e}"); res[sid] = 0
            self._pause()
        return res
