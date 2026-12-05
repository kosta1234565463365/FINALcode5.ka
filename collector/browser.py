# collector/browser.py v2.0 — правильное ожидание сессии ServicePipe + _SPUID в БД и cookie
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
SP_COOKIES = ("spid", "spjs")
SETTLE_SEC = 12


class BrowserManager:
    """Управляет жизненным циклом браузера Camoufox."""

    def __init__(self):
        self._cm: Optional[Camoufox] = None
        self._browser: Optional[Any] = None
        self._page: Optional[Any] = None
        self._request_count: int = 0
        self._is_alive: bool = False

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
            self._wait_session()
            self._request_count = 0
            self._is_alive = True
            logger.info("[Browser] Camoufox запущен и готов")
        except Exception as e:
            logger.error(f"[Browser] Ошибка запуска: {e}")
            self.stop()
            raise

    def _cookie_names(self):
        try:
            return {c.get("name") for c in self._page.context.cookies()}
        except Exception:
            return set()

    def _wait_session(self, timeout: int = 75) -> None:
        """1) ждём куки ServicePipe 2) даём сайту завершить свои запросы 3) берём _SPUID."""
        deadline = time.time() + timeout
        ok = False
        while time.time() < deadline:
            names = self._cookie_names()
            if all(n in names for n in SP_COOKIES):
                ok = True
                break
            time.sleep(1)
        logger.info(f"[Browser] Куки ServicePipe: {'получены' if ok else 'НЕ получены'}")

        time.sleep(SETTLE_SEC)

        spuid = ""
        for _ in range(20):
            try:
                spuid = self._page.evaluate("localStorage.getItem('_SPUID')") or ""
            except Exception:
                spuid = ""
            if spuid:
                break
            time.sleep(1)

        if spuid:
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
            logger.info(f"[Browser] _SPUID получен и сохранён: {spuid[:8]}...")
        else:
            logger.warning("[Browser] _SPUID не получен, продолжаем на свой риск")

    def restart(self) -> None:
        logger.info("[Browser] Перезапуск...")
        self.stop()
        gc.collect()
        time.sleep(2)
        self.start()

    def stop(self) -> None:
        self._is_alive = False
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
