# core/outbox.py v1.1 CANON — единственный гейт отправки в Telegram + webp→JPEG + fallback
import asyncio, time, logging
from datetime import datetime
from core.config import (MSK, TG_MAX_PER_SEC, TG_MAX_PER_MIN, NIGHT_FROM, NIGHT_TO,
                         DIGEST_HOUR, DIGEST_MINUTE)
from core import db
from utils import media

logger = logging.getLogger(__name__)
_sec_bucket = [0, 0.0]
_min_bucket = {}


def _is_quiet() -> bool:
    return db.sget("quiet_hours", "1") == "1"


def in_quiet_now() -> bool:
    if not _is_quiet(): return False
    now = datetime.now(MSK).strftime("%H:%M")
    return now >= NIGHT_FROM or now < NIGHT_TO


def _rate_ok(uid: int) -> bool:
    global _sec_bucket
    now = time.time()
    if now - _sec_bucket[1] > 1.0:
        _sec_bucket = [0, now]
    if _sec_bucket[0] >= TG_MAX_PER_SEC:
        return False
    _sec_bucket[0] += 1
    b = _min_bucket.get(uid, [0, now])
    if now - b[1] > 60:
        b = [0, now]
    if b[0] >= TG_MAX_PER_MIN:
        _min_bucket[uid] = b
        return False
    b[0] += 1
    _min_bucket[uid] = b
    return True


def deliver_at(kind: str) -> int:
    now = datetime.now(MSK)
    if kind == "critical" or not in_quiet_now():
        return db.now_ts()
    target = now.replace(hour=DIGEST_HOUR, minute=DIGEST_MINUTE, second=0, microsecond=0)
    if now.hour >= NIGHT_FROM:
        from datetime import timedelta
        target += timedelta(days=1)
    return int(target.timestamp())


async def _prepare_photo(photo):
    """URL не-jpeg (webp Магнита, s3) → скачиваем и конвертируем в JPEG."""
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


async def send(bot, user_id: int, kind: str = "info", text: str = "",
               photo=None, media=None, reply_markup=None) -> dict:
    if db.kill_switch():
        return {"ok": False, "reason": "kill_switch"}
    u = db.get_user(user_id)
    if u and u["muted"] and kind != "critical":
        return {"ok": False, "reason": "muted"}
    when = deliver_at(kind)
    if when > db.now_ts() + 5:
        db.outbox_add(user_id, kind, text, photo if isinstance(photo, str) else "",
                      media, reply_markup, when)
        return {"ok": True, "deferred": True, "at": when}
    while not _rate_ok(user_id):
        await asyncio.sleep(0.4)
    if kind == "photo" and photo:
        photo = await _prepare_photo(photo)
    try:
        if kind == "album" and media:
            m = await bot.send_media_group(user_id, media=media)
            mid = m[0].message_id if m else None
        elif kind == "photo" and photo:
            try:
                m = await bot.send_photo(user_id, photo, caption=text, reply_markup=reply_markup)
            except Exception as e:
                logger.warning(f"[Outbox] photo failed → text: {str(e)[:90]}")
                m = await bot.send_message(user_id, text, reply_markup=reply_markup)
        else:
            m = await bot.send_message(user_id, text, reply_markup=reply_markup)
        db.log_sent(user_id, kind, m.message_id)
        return {"ok": True, "message_id": m.message_id}
    except Exception as e:
        logger.error(f"[Outbox] send {user_id}: {e}")
        db.outbox_add(user_id, kind, text, photo if isinstance(photo, str) else "",
                      media, reply_markup, db.now_ts() + 120)
        return {"ok": False, "reason": str(e)}


async def send_many(bot, user_ids, kind: str, text: str, photo=None, reply_markup=None):
    ok = 0
    for uid in user_ids:
        r = await send(bot, uid, kind, text, photo, reply_markup=reply_markup)
        ok += 1 if r.get("ok") else 0
        await asyncio.sleep(0.05)
    return ok
