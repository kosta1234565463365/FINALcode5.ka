# bot/main.py v4.6 CANON — + промокод, магазины пользователя, раздел скидок магазина
import os
import asyncio
import logging
from pathlib import Path
from datetime import datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from core import db, dbpool
from core import config as cfg
from bot import keyboards as kb, uifix
from bot.sender import sender_loop
from bot.handlers import promo
from bot.handlers import city
from bot.handlers import store_deals
from bot.handlers import (fixes, start, user, owner, stores, filters, access, team, testing, tester,
                          operator, accountant, stats, tariffs, texts, channel,
                          mass_discount, mass_call, programming, sim_handlers)

try:
    from bot.handlers import user_stores
except Exception:
    user_stores = None

def load_env() -> None:
    p = Path(__file__).resolve().parent.parent / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

async def _critical_loop(bot):
    while True:
        try:
            h = datetime.now(cfg.MSK).hour
            if h >= 23 or h < 8:
                await asyncio.sleep(60)
                continue
            for a in db.due_critical_alerts():
                await bot.send_message(cfg.owner_id(), f"🚨 ОЧЕНЬ СРОЧНО!\n{a['text']}",
                                       reply_markup=kb.alert_kb(a["id"], a["store_id"]))
                db.mark_repeat(a["id"])
        except Exception:
            pass
        await asyncio.sleep(60)

async def _digest_loop(bot):
    last = ""
    while True:
        try:
            now = datetime.now(cfg.MSK)
            if now.hour == 9 and last != now.strftime("%Y-%m-%d"):
                last = now.strftime("%Y-%m-%d")
                since = db.now_ts() - 86400
                c = db.get_conn()
                adm = c.execute("SELECT COUNT(*) c FROM audit_log WHERE actor_role='admin' AND ts>=?", (since,)).fetchone()["c"]
                refs = c.execute("SELECT COUNT(*) c FROM refunds WHERE created_at>=?", (since,)).fetchone()["c"]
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

async def _jobs_loop(bot):
    last_ref = last_sla = last_notsd = last_sup = ""
    while True:
        try:
            now = datetime.now(cfg.MSK)
            day = now.strftime("%Y-%m-%d")
            hm = now.strftime("%H:%M")

            if hm >= "03:10" and last_ref != day:
                last_ref = day
                c = db.get_conn()
                due = c.execute("""SELECT r.* FROM referrals r JOIN users u ON u.user_id=r.referred_id
                                   WHERE r.bonus_granted_at IS NULL AND r.bonus_revoked_at IS NULL
                                   AND u.active_until>? AND r.created_at<=?""",
                                (db.now_ts(), db.now_ts() - cfg.REF_ACTIVE_DAYS * 86400)).fetchall()
                for r in due:
                    c.execute("UPDATE referrals SET bonus_granted_at=? WHERE id=?", (db.now_ts(), r["id"]))
                    c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (cfg.REF_BONUS_RUB, r["referrer_id"]))
                    c.execute("INSERT INTO balance_ledger (user_id,amount,op_type,ref_id,description,ts) VALUES(?,?,?,?,?,?)",
                              (r["referrer_id"], cfg.REF_BONUS_RUB, "ref_bonus", r["id"], "бонус за друга", db.now_ts()))
                c.commit()
                c.close()
                for r in due:
                    await bot.send_message(r["referrer_id"],
                                           f"🎉 Ваш друг оформил подписку! Вам начислено +{cfg.REF_BONUS_RUB} ₽ на баланс.")

            if hm >= "03:20" and last_sla != day:
                last_sla = day
                c = db.get_conn()
                exp = c.execute("SELECT * FROM tester_assignments WHERE status='open' AND sla_deadline<?", (db.now_ts(),)).fetchall()
                for a in exp:
                    c.execute("UPDATE tester_assignments SET assigned_to=0 WHERE id=?", (a["id"],))
                c.commit()
                c.close()
                if exp:
                    db.add_alert(f"⏰ SLA 24ч: {len(exp)} заданий возвращены в очередь", "warn")

            if hm >= "03:30" and last_notsd != day:
                last_notsd = day
                c = db.get_conn()
                tot = c.execute("SELECT COUNT(*) c FROM tester_reports WHERE ts>=?", (db.now_ts() - 86400,)).fetchone()["c"]
                no = c.execute("SELECT COUNT(*) c FROM tester_reports WHERE ts>=? AND tsd_price IS NULL", (db.now_ts() - 86400,)).fetchone()["c"]
                c.close()
                if tot and no / tot > cfg.NO_TSD_ALERT:
                    db.add_alert(f"🧪 «Нет ТСД» в {no / tot:.0%} отчётов за сутки (>30%)", "warn")

            if hm >= "21:35" and last_sup != day:
                last_sup = day
                c = db.get_conn()
                avg = c.execute("SELECT AVG(rating) r FROM tickets WHERE rating>0 AND closed_at>=?", (db.now_ts() - 86400,)).fetchone()["r"]
                cnt = c.execute("SELECT COUNT(*) c FROM tickets WHERE closed_at>=?", (db.now_ts() - 86400,)).fetchone()["c"]
                c.close()
                if cnt:
                    db.add_alert(f"⭐️ Средняя оценка поддержки за день: {avg or 0:.2f} ({cnt} закрытых)", "info")
        except Exception:
            pass
        await asyncio.sleep(60)

async def main() -> None:
    load_env()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("❌ BOT_TOKEN не задан")
    logging.basicConfig(level=logging.INFO)
    dbpool.install()
    db.init_schema()
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    uifix.install(bot, dp)
    dp.include_router(uifix.router)          # отмена ввода — раньше всех
    dp.include_router(promo.router)          # промокод 12345
    dp.include_router(fixes.router)
    dp.include_router(city.router)
    dp.include_router(store_deals.router)    # раздел скидок магазина
    if user_stores is not None:
        dp.include_router(user_stores.router)
    for mod in (start, owner, stores, filters, access, team, testing, tester, operator,
                accountant, stats, tariffs, texts, channel, mass_discount, mass_call,
                programming, sim_handlers, user):   # user ПОСЛЕДНИМ
        dp.include_router(mod.router)
    dp.include_router(fixes.router_tail)
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(sender_loop(bot))
    asyncio.create_task(channel.post_loop(bot))
    asyncio.create_task(operator.start_dispatch(bot))
    asyncio.create_task(_critical_loop(bot))
    asyncio.create_task(_digest_loop(bot))
    asyncio.create_task(_jobs_loop(bot))
    try:
        await bot.send_message(cfg.owner_id(), "✅ Бот готов к работе (v4.6, уведомления по магазинам)")
    except Exception:
        pass
    logging.info("🤖 Бот v4.6 запущен, polling...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
