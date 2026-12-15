# bot/sender.py v3.1 CANON — очередь → outbox; карточки с кнопками; >3 скидок → альбом с номерами
import asyncio, logging
from datetime import datetime
from aiogram import Bot
from core import db, outbox
from core.config import MSK, MICRO_PAUSE, ALBUM_MAX
from bot import keyboards as kb, cards

logger = logging.getLogger(__name__)

def _card_text(n):
    kind = n["kind"] or "real"
    if kind == "suspicious":
        return cards.deal_suspicious(n["name"], n["reg"], n["price"],
                                     round((1 - n["price"] / n["reg"]) * 100) if n["reg"] else 0,
                                     n["reg"], n["pct"], max(0.0, n["reg"] - n["price"]), "—", "—",
                                     n["stock"], n["addr"], n["plu"])
    if kind == "hidden":
        return cards.deal_hidden(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])
    if kind == "restock":
        return cards.restock(n["name"], n["price"], n["pct"], 0, n["stock"], n["addr"])
    if kind == "lower":
        return cards.price_lower(n["name"], n["reg"], n["price"], n["addr"], n["store_id"])
    return cards.deal_real(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])

async def _digest(bot: Bot):
    conn = db.get_conn()
    uids = [r["user_id"] for r in conn.execute("SELECT DISTINCT user_id FROM notifications WHERE sent=0")]
    conn.close()
    for uid in uids:
        rows = [n for n in db.pending_notifications(500) if n["user_id"] == uid]
        if not rows: continue
        lines = ["🌙 НОЧНОЙ ДАЙДЖЕСТ (21:30–06:00)\n"]
        for i, n in enumerate(rows, 1):
            lines.append(f"{i}. {n['name']} — {n['price']:.0f}₽ (-{n['pct']}%) | {n['addr']}")
        await outbox.send(bot, uid, "\n".join(lines), silent=True, kind="digest")
        db.mark_sent([n["id"] for n in rows])

async def _send_one(bot, n):
    reply = db.get_msg(n["user_id"], n["store_id"], n["plu"]) if n["kind"] in ("restock", "morning8", "lower") else None
    mk = kb.card_kb(n["plu"], hidden=(n["kind"] == "hidden"), staff=False)
    mid = await outbox.send(bot, n["user_id"], _card_text(n), photo=n["img_url"] or None,
                            reply_to=reply, silent=bool(n["silent"]),
                            kind=n["kind"], store_id=n["store_id"], plu=n["plu"])
    if mid:
        db.mark_sent([n["id"]])
    return mid

async def _send_album(bot, uid, rows):
    from utils import media
    items = [{"img": r["img_url"]} for r in rows[:ALBUM_MAX]]
    album = await media.build_album(items)
    if album:
        from aiogram.types import InputMediaPhoto
        group = [m if isinstance(m, InputMediaPhoto) else InputMediaPhoto(media=m) for m in album]
        await bot.send_media_group(uid, group)
    groups = {}
    for i, r in enumerate(rows, 1):
        groups.setdefault(r["addr"], []).append((i, r["name"], r["price"], r["pct"]))
    txt = cards.album_list(list(groups.items()))
    btns = [(str(i), f"user:nc:{r['id']}") for i, r in enumerate(rows, 1)]
    await bot.send_message(uid, txt, reply_markup=kb._kb(btns, 5))
    db.mark_sent([r["id"] for r in rows])

async def sender_loop(bot: Bot):
    logger.info("[Sender] цикл рассылки запущен (outbox, карточки+альбомы)")
    digested_date = ""
    while True:
        try:
            now = datetime.now(MSK)
            if now.hour == 6 and digested_date != now.strftime("%Y-%m-%d"):
                await _digest(bot); digested_date = now.strftime("%Y-%m-%d")
            rows = db.pending_notifications(200)
            by_user = {}
            for n in rows:
                by_user.setdefault(n["user_id"], []).append(n)
            for uid, ur in by_user.items():
                g = outbox.gate(uid, ur[0]["store_id"], ur[0]["kind"])
                if g == "deny":
                    db.mark_sent([n["id"] for n in ur]); continue
                if g == "defer":
                    continue
                if len(ur) > 3:
                    await _send_album(bot, uid, ur)
                else:
                    for n in ur:
                        await _send_one(bot, n)
                await asyncio.sleep(MICRO_PAUSE)
            await asyncio.sleep(5)
        except Exception as e:
            logger.error(f"[Sender] {e}"); await asyncio.sleep(5)
