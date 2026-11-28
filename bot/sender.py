# bot/sender.py v3.0 CANON — очередь → outbox, ночной дайджест 06:00
import asyncio, logging
from datetime import datetime
from aiogram import Bot
from core import db, outbox
from core.config import MSK

logger = logging.getLogger(__name__)

def _card(n):
    warn = " ⚠️ (Мало!)" if n["stock"] <= 2 else ""
    return (f"{n['tag']}\n\n🛍 <b>{n['name']}</b>\n"
            f"💸 Цена сейчас: {n['price']:.0f} ₽\n🏷 Обычная цена: {n['reg']:.0f} ₽\n"
            f"📦 Остаток в магазине: {n['stock']:.0f} шт.{warn}\n"
            f"🏪 Магазин: {n['addr']}\n🔢 Артикул (PLU): {n['plu']}")

async def _digest(bot: Bot):
    conn = db.get_conn()
    uids = [r["user_id"] for r in conn.execute("SELECT DISTINCT user_id FROM notifications WHERE sent=0")]
    conn.close()
    for uid in uids:
        rows = db.pending_notifications(500)
        mine = [n for n in rows if n["user_id"] == uid]
        if not mine: continue
        lines = ["🌙 НОЧНОЙ ДАЙДЖЕСТ (21:30–06:00)\n"]
        for i, n in enumerate(mine, 1):
            lines.append(f"{i}. {n['name']} — {n['price']:.0f}₽ (-{n['pct']}%) | {n['addr']}")
        await outbox.send(bot, uid, "\n".join(lines), silent=True, kind="digest")
        db.mark_sent([n["id"] for n in mine])

async def sender_loop(bot: Bot):
    logger.info("[Sender] цикл рассылки запущен (outbox)")
    digested_date = ""
    while True:
        try:
            now = datetime.now(MSK)
            if now.hour == 6 and digested_date != now.strftime("%Y-%m-%d"):
                await _digest(bot); digested_date = now.strftime("%Y-%m-%d")
            rows = db.pending_notifications(30)
            for n in rows:
                g = outbox.gate(n["user_id"], n["store_id"], n["kind"])
                if g == "deny":
                    db.mark_sent([n["id"]]); continue
                if g == "defer":
                    continue
                reply = db.get_msg(n["user_id"], n["store_id"], n["plu"]) if n["kind"] in ("restock", "morning8") else None
                mid = await outbox.send(bot, n["user_id"], _card(n), photo=n["img_url"] or None,
                                        reply_to=reply, silent=bool(n["silent"]),
                                        kind=n["kind"], store_id=n["store_id"], plu=n["plu"])
                if mid: db.mark_sent([n["id"]])
            await asyncio.sleep(5)
        except Exception as e:
            logger.error(f"[Sender] {e}"); await asyncio.sleep(5)
