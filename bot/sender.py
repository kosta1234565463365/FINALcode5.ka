# bot/sender.py v4.0 — одно уведомление на магазин + кнопка «Посмотреть скидки»
import asyncio, logging
from datetime import datetime
from aiogram import Bot
from core import db, outbox
from core.config import MSK, MICRO_PAUSE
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
        if not rows:
            continue
        lines = ["🌙 ДАЙДЖЕСТ\n"]
        for i, n in enumerate(rows, 1):
            lines.append(f"{i}. {n['name']} — {n['price']:.0f}₽ (-{n['pct']}%) | {n['addr']}")
        await outbox.send(bot, uid, "\n".join(lines), silent=True, kind="digest")
        db.mark_sent([n["id"] for n in rows])


def _notice_text(sid, rows):
    """Короткое уведомление: адрес, счётчик, топ-3 превью."""
    addr = rows[0]["addr"] or sid
    net = ""
    s = db.get_store(sid)
    if s:
        net = {"pyaterochka": "🟣 ", "magnit": "🔴 ", "dixy": "🟡 "}.get(s["network"] or "", "")
    best = max((r["pct"] or 0) for r in rows)
    top = sorted(rows, key=lambda r: -(r["pct"] or 0))[:3]
    lines = [f"{net}<b>{addr}</b>",
             f"Обнаружено скидок: <b>{len(rows)}</b> · лучшая <b>−{best:.0f}%</b>", ""]
    for r in top:
        lines.append(f"• {r['name']} — <b>{r['price']:.0f} ₽</b> (−{r['pct']:.0f}%)")
    if len(rows) > 3:
        lines.append(f"<i>…и ещё {len(rows) - 3} в разделе</i>")
    return "\n".join(lines)


async def _send_notice(bot, uid, sid, rows):
    """Одно сообщение на магазин. Кнопка ведёт в раздел со всеми скидками точки.
    Прямая отправка — как в канонном _send_album; gate проверен вызывающим."""
    mk = kb._kb([("🛒 Посмотреть скидки", f"user:sd:{sid}")], 1)
    try:
        m = await bot.send_message(uid, _notice_text(sid, rows),
                                   parse_mode="HTML", reply_markup=mk)
        db.mark_sent([r["id"] for r in rows])
        return m.message_id
    except Exception as e:
        es = str(e)
        if "Forbidden" in es or "blocked" in es:
            db.set_user_field(uid, "blocked", 1)
        logger.error(f"[Sender] {uid}/{sid}: {es[:110]}")
        return None


async def sender_loop(bot: Bot):
    logger.info("[Sender] цикл рассылки запущен (одно сообщение на магазин)")
    digested_date = ""
    while True:
        try:
            now = datetime.now(MSK)
            if now.hour == 6 and digested_date != now.strftime("%Y-%m-%d"):
                await _digest(bot)
                digested_date = now.strftime("%Y-%m-%d")
            rows = db.pending_notifications(200)
            by_user = {}
            for n in rows:
                by_user.setdefault(n["user_id"], []).append(n)
            for uid, ur in by_user.items():
                g = outbox.gate(uid, ur[0]["store_id"], ur[0]["kind"])
                if g == "deny":
                    db.mark_sent([n["id"] for n in ur])
                    continue
                if g == "defer":
                    continue
                by_store = {}
                for n in ur:
                    by_store.setdefault(n["store_id"], []).append(n)
                for sid, srows in by_store.items():
                    sg = outbox.gate(uid, sid, "digest")
                    if sg == "deny":
                        db.mark_sent([r["id"] for r in srows])
                        continue
                    if sg != "allow":
                        continue
                    await _send_notice(bot, uid, sid, srows)
                    await asyncio.sleep(MICRO_PAUSE)
                await asyncio.sleep(MICRO_PAUSE)
            await asyncio.sleep(5)
        except Exception as e:
            logger.error(f"[Sender] {e}")
            await asyncio.sleep(5)
