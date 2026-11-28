# bot/main.py v4.0 CANON — точка входа: все роутеры + фоновые циклы
import os
import asyncio
import logging
from pathlib import Path
from datetime import datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from core import db
from core import config as cfg
from bot import keyboards as kb
from bot.sender import sender_loop
from bot.handlers import (start, user, owner, stores, access, team, testing, tester,
                          operator, accountant, stats, tariffs, texts, channel,
                          mass_discount, mass_call, programming, sim_handlers)


def load_env() -> None:
    p = Path(__file__).resolve().parent.parent / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


async def _critical_loop(bot):
    """Повтор «ОЧЕНЬ СРОЧНО» каждые 5 минут, пока не нажато «Прочитано»."""
    while True:
        try:
            for a in db.due_critical_alerts():
                await bot.send_message(cfg.owner_id(), f"🚨 ОЧЕНЬ СРОЧНО!\n{a['text']}",
                                       reply_markup=kb.alert_kb(a["id"], a["store_id"]))
                db.mark_repeat(a["id"])
        except Exception:
            pass
        await asyncio.sleep(60)


async def _digest_loop(bot):
    """Дайджест безопасности владельцу в 09:00."""
    last = ""
    while True:
        try:
            now = datetime.now(cfg.MSK)
            if now.hour == 9 and last != now.strftime("%Y-%m-%d"):
                last = now.strftime("%Y-%m-%d")
                since = db.now_ts() - 86400
                c = db.get_conn()
                adm = c.execute("SELECT COUNT(*) c FROM audit_log WHERE actor_role='admin' AND ts>=?", (since,)).fetchone()["c"]
                refs = c.execute("SELECT COUNT(*) c FROM refunds WHERE ts>=?", (since,)).fetchone()["c"]
                comps = c.execute("SELECT COUNT(*) c FROM audit_log WHERE action='compensation_3d' AND ts>=?", (since,)).fetchone()["c"]
                fails = c.execute("SELECT COUNT(*) c FROM audit_log WHERE action LIKE 'code_fail%' AND ts>=?", (since,)).fetchone()["c"]
                c.close()
                await bot.send_message(cfg.owner_id(),
                    "🔐 Дайджест безопасности за 24ч:\n"
                    f"• действий админов: {adm}\n• возвратов: {refs}\n"
                    f"• компенсаций +3 дня: {comps}\n• ошибок кодов: {fails}")
        except Exception:
            pass
        await asyncio.sleep(300)


async def main() -> None:
    load_env()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("❌ BOT_TOKEN не задан")
    logging.basicConfig(level=logging.INFO)
    db.init_schema()
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    for mod in (start, user, owner, stores, access, team, testing, tester, operator,
                accountant, stats, tariffs, texts, channel, mass_discount, mass_call,
                programming, sim_handlers):
        dp.include_router(mod.router)
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(sender_loop(bot))          # рассылка карточек из очереди
    asyncio.create_task(channel.post_loop(bot))    # автопубликация постов + авто-плашка
    asyncio.create_task(operator.start_dispatch(bot))  # развоз тикетов операторам на смене
    asyncio.create_task(_critical_loop(bot))       # повторы «ОЧЕНЬ СРОЧНО»
    asyncio.create_task(_digest_loop(bot))         # дайджест 09:00
    logging.info("🤖 Бот v4 запущен, polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
