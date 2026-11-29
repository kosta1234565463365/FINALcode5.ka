# bot/handlers/programming.py v1.1 CANON — пульт: пульс, логи, traceback, RAM (без drop_caches), прокси, службы, БД, KILL SWITCH
import os, subprocess, shutil, asyncio
from datetime import datetime
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile
from core import db, tasks
from core.config import MSK, BASE_DIR, CRIT_RAM
from bot import keyboards as kb
from bot.handlers.start import role_of

router = Router()

def _ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

def _mem():
    tot = av = 0
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemTotal:"): tot = int(line.split()[1]) // 1024
            if line.startswith("MemAvailable:"): av = int(line.split()[1]) // 1024
    return tot, av

def _uptime():
    try: return int(float(open("/proc/uptime").read().split()[0]))
    except Exception: return 0

def _svc(name):
    try: return subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception: return "unknown"

@router.callback_query(F.data == "prog:main")
async def pmain(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    tot, av = _mem(); used = tot - av
    du = shutil.disk_usage(str(BASE_DIR))
    up = _uptime()
    try: load = os.getloadavg()[0]
    except Exception: load = 0.0
    c = db.get_conn()
    waves = c.execute("SELECT COUNT(*) c FROM wave_schedule WHERE date=? AND executed=1", (datetime.now(MSK).strftime("%Y-%m-%d"),)).fetchone()["c"]
    tq = c.execute("SELECT COUNT(*) c FROM task_queue WHERE status='pending'").fetchone()["c"]
    errs = c.execute("SELECT COUNT(*) c FROM crash_log WHERE ts>=?", (db.now_ts() - 86400,)).fetchone()["c"]
    size = os.path.getsize(db.DB_PATH) // 2**20 if os.path.exists(db.DB_PATH) else 0
    prices = c.execute("SELECT COUNT(*) c FROM prices").fetchone()["c"]
    c.close()
    pct = used * 100 // tot if tot else 0
    txt = (f"⚙️ ПУЛЬС СИСТЕМЫ И СЕРВЕРА ({datetime.now(MSK).strftime('%d.%m %H:%M')} MSK)\n"
           f"🖥 Железо VPS:\n• CPU load: {load:.2f}\n• RAM: {used} МБ / {tot} МБ ({pct}%) {'🟢' if pct < CRIT_RAM else '🔴'}\n"
           f"• Диск: {du.used // 2**30} ГБ / {du.total // 2**30} ГБ\n• Uptime: {up // 86400} дн. {up % 86400 // 3600} ч.\n"
           f"🤖 Процессы:\n• Бот (5ka-bot): {_svc('5ka-bot')}\n• Парсер (5ka-collector): {_svc('5ka-collector')}\n"
           f"📡 Сбор:\n• Волн выполнено сегодня: {waves}\n• Очередь задач: {tq} | Ошибок за сутки: {errs}\n"
           f"🗄 БД: {size} МБ | записей prices: {prices} | VACUUM: {db.sget('vacuum_ts', '—')}")
    await cb.message.edit_text(txt, reply_markup=kb.prog_kb()); await cb.answer()

@router.callback_query(F.data == "prog:logs")
async def plogs(cb: CallbackQuery):
    r = subprocess.run(["journalctl", "-u", "5ka-collector", "-n", "30", "--no-pager"], capture_output=True, text=True, timeout=15)
    lines = []
    for ln in (r.stdout or "").splitlines():
        mark = "🔴" if "ERROR" in ln or "Traceback" in ln else "🟡" if "WARNING" in ln else "🟢"
        lines.append(f"{mark} {ln[:90]}")
    await cb.message.answer("📜 Живые логи парсера (30 строк):\n" + "\n".join(lines),
                            reply_markup=kb._kb([("📥 Скачать .log", "prog:logdl"), ("🔙 Назад", "prog:main")]))
    await cb.answer()

@router.callback_query(F.data == "prog:logdl")
async def plogdl(cb: CallbackQuery):
    r = subprocess.run(["journalctl", "-u", "5ka-collector", "--since", "today", "--no-pager"], capture_output=True, text=True, timeout=25)
    await cb.message.answer_document(BufferedInputFile((r.stdout or "").encode(), filename="collector.log"))
    await cb.answer()

@router.callback_query(F.data == "prog:crash")
async def pcrash(cb: CallbackQuery):
    c = db.get_conn(); rs = c.execute("SELECT * FROM crash_log ORDER BY id DESC LIMIT 10").fetchall(); c.close()
    txt = "🚨 Traceback-трекер:\n" + ("\n".join(f"{r['service']} | {r['file']}:{r['line']} | {(r['error'] or '')[:60]}" for r in rs) or "пусто")
    await cb.message.answer(txt, reply_markup=kb.back("prog:main")); await cb.answer()

@router.callback_query(F.data == "prog:ram")
async def pram(cb: CallbackQuery):
    tasks.enqueue("ram_clean", {})
    m = await cb.message.answer("🧹 Перезапускаю браузер парсера + gc.collect()…")
    res = ""
    for _ in range(20):
        await asyncio.sleep(3)
        res = db.sget("ram_clean_result", "")
        if res: break
    db.sset("ram_clean_result", "")
    await m.edit_text(f"✅ Очищено! Освобождено ~{res or 0} МБ (drop_caches не используется).")
    await cb.answer()

@router.callback_query(F.data == "prog:proxy")
async def pproxy(cb: CallbackQuery):
    c = db.get_conn(); rs = c.execute("SELECT proxy, code, COUNT(*) c FROM proxy_stats GROUP BY proxy, code").fetchall(); c.close()
    txt = "🌐 Здоровье прокси:\n" + ("\n".join(f"{r['proxy'] or 'direct'} | HTTP {r['code']}: {r['c']}" for r in rs) or "нет данных")
    await cb.message.answer(txt, reply_markup=kb.back("prog:main")); await cb.answer()

@router.callback_query(F.data == "prog:wave")
async def pwave(cb: CallbackQuery):
    tasks.enqueue("wave_now", {})
    await cb.answer("▶️ Внеплановый круг запущен", show_alert=True)

@router.callback_query(F.data == "prog:pause")
async def ppause(cb: CallbackQuery):
    v = "0" if db.sget("parser_pause", "0") == "1" else "1"
    db.sset("parser_pause", v)
    await cb.answer("⏸ Парсер на паузе" if v == "1" else "▶️ Парсер возобновлён", show_alert=True)

@router.callback_query(F.data == "prog:rc")
async def prc(cb: CallbackQuery):
    subprocess.Popen(["systemctl", "restart", "5ka-collector"])
    await cb.answer("♻️ Рестарт парсера", show_alert=True)

@router.callback_query(F.data == "prog:rb")
async def prb(cb: CallbackQuery):
    await cb.answer("♻️ Рестарт бота через 3 сек…", show_alert=True)
    subprocess.Popen(["sh", "-c", "sleep 3; systemctl restart 5ka-bot"])

@router.callback_query(F.data == "prog:vacuum")
async def pvac(cb: CallbackQuery):
    p = db.DB_PATH; before = os.path.getsize(p)
    c = db.get_conn(); c.execute("VACUUM"); c.close()
    db.sset("vacuum_ts", str(db.now_ts()))
    await cb.answer(f"🗜 Сжато: {before // 2**20} МБ → {os.path.getsize(p) // 2**20} МБ", show_alert=True)

@router.callback_query(F.data == "prog:kill")
async def pkill(cb: CallbackQuery):
    v = "0" if db.kill_switch() else "1"
    db.sset("kill_switch", v)
    await cb.answer("⛔ KILL SWITCH: всё остановлено" if v == "1" else "✅ KILL SWITCH снят", show_alert=True)

@router.callback_query(F.data == "prog:backup")
async def pbackup(cb: CallbackQuery):
    from scripts import backup as bkp
    path, sha = bkp.run_backup()
    await cb.answer(f"📦 Бэкап: {path.name} sha256={sha[:12]}", show_alert=True)
