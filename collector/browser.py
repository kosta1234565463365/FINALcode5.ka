# collector/browser.py v5.0 — ждём дозревания сессии до 180 сек, проба по рабочему магазину
import gc
import time
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Any

from camoufox.sync_api import Camoufox
from core.config import (
    BROWSER_RESTART_AFTER_REQUESTS,
    SLEEP_START,
    SLEEP_END,
)

logger = logging.getLogger(__name__)
MSK = timezone(timedelta(hours=3))
SITE_URL = "https://" + "5ka.ru/"
API_HOST = "https://5d." + "5ka.ru"
SP_COOKIES = ("spid", "spjs")
COOKIE_WAIT = 60
API_WAIT = 180
PROBE_EVERY = 5

_JS = ('async (u) => { try { const r = await fetch(u, {credentials: "include"}); '
       'return {s: r.status, t: (await r.text()).slice(0, 120)}; } '
       'catch(e) { return {s: 0, t: String(e)}; } }')


def _probe_store() -> str:
    """Магазин с наибольшим числом записей цен = заведомо рабочий."""
    try:
        from core import db
        c = db.get_conn()
        r = c.execute("SELECT store_id FROM prices WHERE store_id NOT LIKE 'L%' "
                      "GROUP BY store_id ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
        c.close()
        if r:
            return r["store_id"]
    except Exception:
        pass
    return "5156"


class BrowserManager:
    """Управляет жизненным циклом браузера Camoufox."""

    def __init__(self):
        self._cm: Optional[Camoufox] = None
        self._browser: Optional[Any] = None
        self._page: Optional[Any] = None
        self._request_count: int = 0
        self._is_alive: bool = False
        self.api_ready: bool = False

    @property
    def page(self):
        if not self._is_alive or self._page is None:
            self.start()
        return self._page

    @property
    def request_count(self) -> int:
        return self._request_count

    def increment_request(self) -> None:
        self._request_count += 1
        if self._request_count >= BROWSER_RESTART_AFTER_REQUESTS:
            logger.info(f"[Browser] Лимит {BROWSER_RESTART_AFTER_REQUESTS} запросов, перезапуск...")
            self.restart()

    def is_sleep_time(self) -> bool:
        current = datetime.now(MSK).strftime("%H:%M")
        return current >= SLEEP_START or current < SLEEP_END

    # ---------- запуск ----------
    def start(self) -> None:
        if self._is_alive and self._page is not None:
            return
        logger.info("[Browser] Запуск Camoufox...")
        try:
            self._cm = Camoufox(headless=True, i_know_what_im_doing=True)
            self._browser = self._cm.__enter__()
            self._page = self._browser.new_page()
            try:
                self._page.goto(SITE_URL, wait_until="domcontentloaded", timeout=60000)
            except Exception as e:
                logger.warning(f"[Browser] goto: {str(e)[:90]}")
            self.api_ready = self._wait_api()
            self._save_spuid()
            self._request_count = 0
            self._is_alive = True
            logger.info(f"[Browser] Camoufox готов, каталог {'✅ отвечает' if self.api_ready else '❌ молчит'}")
        except Exception as e:
            logger.error(f"[Browser] Ошибка запуска: {e}")
            self.stop()
            raise

    def _cookie_names(self):
        try:
            return {c.get("name") for c in self._page.context.cookies()}
        except Exception:
            return set()

    def _probe_url(self) -> str:
        return f"{API_HOST}/api/catalog/v2/stores/{_probe_store()}/categories?mode=store&include_restrict=true"

    def _probe(self) -> int:
        try:
            r = self._page.evaluate(_JS, self._probe_url())
            return int(r.get("s") or 0)
        except Exception:
            return -1

    def _wait_api(self) -> bool:
        deadline = time.time() + COOKIE_WAIT
        got = False
        while time.time() < deadline:
            if all(n in self._cookie_names() for n in SP_COOKIES):
                got = True
                break
            time.sleep(1)
        logger.info(f"[Browser] Куки ServicePipe: {'получены' if got else 'НЕ получены'}")

        t0 = time.time()
        deadline = t0 + API_WAIT
        last = None
        while time.time() < deadline:
            s = self._probe()
            if s == 200:
                logger.info(f"[Browser] Каталог ответил 200 через {int(time.time()-t0)} сек — сессия дозрела")
                return True
            if s != last:
                logger.info(f"[Browser] жду сессию ({int(time.time()-t0)} сек), ответ: {s}")
                last = s
            time.sleep(PROBE_EVERY)
        logger.warning(f"[Browser] Каталог не вышел на 200 за {API_WAIT} сек")
        return False

    def ensure_api(self) -> bool:
        if not self._is_alive:
            return False
        if self._probe() == 200:
            self.api_ready = True
            return True
        self.api_ready = self._wait_api()
        if self.api_ready:
            self._save_spuid()
        return self.api_ready

    def _save_spuid(self) -> None:
        spuid = ""
        for _ in range(10):
            try:
                spuid = self._page.evaluate("localStorage.getItem('_SPUID')") or ""
            except Exception:
                spuid = ""
            if spuid:
                break
            time.sleep(1)
        if not spuid:
            logger.warning("[Browser] _SPUID не получен")
            return
        try:
            from core import db
            db.sset("spuid", spuid)
        except Exception:
            pass
        try:
            self._page.context.add_cookies([{
                "name": "_SPUID", "value": spuid,
                "domain": ".5ka.ru", "path": "/",
            }])
        except Exception:
            pass
        logger.info(f"[Browser] _SPUID сохранён: {spuid[:8]}...")

    # ---------- обслуживание ----------
    def restart(self) -> None:
        logger.info("[Browser] Перезапуск...")
        self.stop()
        gc.collect()
        time.sleep(2)
        self.start()

    def stop(self) -> None:
        self._is_alive = False
        self.api_ready = False
        self._page = None
        if self._cm is not None:
            try:
                self._cm.__exit__(None, None, None)
            except Exception as e:
                logger.warning(f"[Browser] Ошибка остановки: {e}")
            finally:
                self._cm = None
                self._browser = None
        gc.collect()
        logger.info("[Browser] Остановлен")

    def ensure_ready(self) -> None:
        if self.is_sleep_time():
            if self._is_alive:
                logger.info("[Browser] Начало окна сна, остановка...")
                self.stop()
            return
        if not self._is_alive:
            self.start()
