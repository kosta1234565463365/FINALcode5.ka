# core/outbox.py v1.2 CANON — ЕДИНСТВЕННЫЙ выход в Telegram: gates + rate-limit + webp→JPEG
import asyncio, time, logging
from datetime import datetime
from core import db
from core.config import MSK, QUIET_FROM, QUIET_TO, RATE_PER_SEC, MICRO_PAUSE
from utils import media

logger = logging.getLogger(__name__)
_last_send = 0.0
SILENT_STORE = {"paused", "alarm", "broken", "deleted"}


def _in_quiet() -> bool:
    now = datetime.now(MSK).strftime("%H:%M")
    return False  # тихие часы сняты владельцем


def gate(uid, store_id=None, kind='deal', critical=False):
    """Возвращает 'allow' | 'defer' | 'deny'."""
    if db.kill_switch(): return "deny"
    u = db.get_user(uid)
    if not u: return "deny"
    if u["blocked"] or u["is_mute"] or u["is_muted"]: return "deny"
    if store_id:
        s = db.get_store(store_id)
        if s and s["status"] in SILENT_STORE and kind != 'critical': return "deny"
    if _in_quiet() and not critical: return "defer"
    return "allow"


async def _rate():
    global _last_send
    wait = MICRO_PAUSE - (time.monotonic() - _last_send)
    if wait > 0: await asyncio.sleep(wait)
    _last_send = time.monotonic()


async def _prepare_photo(photo):
    """URL не-jpeg (webp Магнита, s3) → скачиваем и конвертируем. None → уйдём текстом."""
    if not isinstance(photo, str) or not photo.startswith("http"):
        return photo
    if media.telegram_safe(photo):
        return photo
    try:
        f = await media.photo_file(photo)
        if f is not None:
            return f
        logger.info("[Outbox] фото не сконвертировалось — уйдём текстом")
    except Exception as e:
        logger.warning(f"[Outbox] prepare photo: {str(e)[:90]}")
    return None


async def send(bot, uid, text, photo=None, reply_to=None, silent=False,
               kind='deal', store_id=None, plu=None, critical=False):
    g = gate(uid, store_id, kind, critical)
    if g != "allow": return None
    await _rate()
    if photo:
        photo = await _prepare_photo(photo)
    try:
        kwargs = {"parse_mode": "HTML", "disable_notification": bool(silent)}
        if reply_to: kwargs["reply_to_message_id"] = reply_to
        if photo:
            try:
                m = await bot.send_photo(uid, photo, caption=text, **kwargs)
            except Exception as e:
                logger.warning(f"[Outbox] photo failed → text: {str(e)[:90]}")
                m = await bot.send_message(uid, text, **kwargs)
        else:
            m = await bot.send_message(uid, text, **kwargs)
        if store_id and plu:
            db.save_msg(uid, store_id, plu, kind, m.message_id)
        return m.message_id
    except Exception as e:
        es = str(e)
        if "Forbidden" in es or "blocked" in es:
            db.set_user_field(uid, "blocked", 1)
        logger.error(f"[Outbox] {uid}: {es}")
        return None
