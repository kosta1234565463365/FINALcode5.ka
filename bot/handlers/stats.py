# bot/handlers/stats.py v1.2 CANON — центр аналитики владельца: все цифры из БД, периоды, срезы, Excel
from datetime import datetime
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile

from core import db
from core import config as cfg
from bot import keyboards as kb
from bot.handlers.start import role_of
from utils.excel import build_xlsx

router = Router()
PERIODS = {"d": 1, "7": 7, "30": 30, "all": None}

def _rng(uid):
    k = db.sget(f"statsperiod:{uid}", "30")
    days = PERIODS.get(k, 30)
    if not days: return 0, k
    return db.now_ts() - days * 86400, k

def _label(k):
    return {"d": "Сегодня", "7": "7 дней", "30": "30 дней", "all": "Всё время"}[k]

def _ram_pct():
    try:
        tot = av = 0
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"): tot = int(line.split()[1])
                if line.startswith("MemAvailable:"): av = int(line.split()[1])
        return round((1 - av / tot) * 100) if tot else 0
    except Exception:
        return 0

def _norm(a):
    if len(a) == 1 and isinstance(a[0], (tuple, list)):
        return tuple(a[0])
    return a

def _q(sql, *a):
    c = db.get_conn(); r = c.execute(sql, _norm(a)).fetchall(); c.close(); return r

def _one(sql, *a):
    c = db.get_conn(); r = c.execute(sql, _norm(a)).fetchone(); c.close(); return r

@router.callback_query(F.data == "stats:main")
async def smain(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner":
        await cb.answer("Только Владелец", show_alert=True); return
    ts, k = _rng(cb.from_user.id)
    day0 = int(datetime.now(cfg.MSK).replace(hour=0, minute=0, second=0).timestamp())
    users = _one("SELECT COUNT(*) c FROM users")["c"]
    new = _one("SELECT COUNT(*) c FROM users WHERE created_at>=?", (ts,))["c"]
    paid = _one("SELECT COUNT(DISTINCT user_id) c FROM payments WHERE status='paid'")["c"]
    conv = paid / users * 100 if users else 0.0
    muted = _one("SELECT COUNT(*) c FROM users WHERE is_mute=1")["c"]
    blocked = _one("SELECT COUNT(*) c FROM users WHERE blocked=1")["c"]
    ref_clicks = _one("SELECT COUNT(*) c FROM referrals")["c"]
    ref_paid = _one("SELECT COUNT(*) c FROM referrals r JOIN users u ON u.user_id=r.referred_id WHERE u.active_until>0")["c"]
    rev = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM payments WHERE status='paid' AND created_at>=?", (ts,))["s"]
    revd = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM payments WHERE status='paid' AND created_at>=?", (day0,))["s"]
    ref_sum = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM refunds WHERE status='done' AND created_at>=?", (ts,))["s"]
    ref_cnt = _one("SELECT COUNT(*) c FROM refunds WHERE status='done' AND created_at>=?", (ts,))["c"]
    rate_np = float(db.sget("npd_rate", "0.04"))
    rec_ok = _one("SELECT COUNT(*) c FROM payments WHERE status='paid' AND receipt_url!=''")["c"]
    rec_no = _one("SELECT COUNT(*) c FROM payments WHERE status='paid' AND receipt_url=''")["c"]
    st = {r["status"]: r["c"] for r in _q("SELECT status, COUNT(*) c FROM stores GROUP BY status")}
    today = datetime.now(cfg.MSK).strftime("%Y-%m-%d")
    waves = _one("SELECT COUNT(*) c FROM wave_schedule WHERE executed=1 AND date=?", (today,))["c"]
    deals = _one("SELECT COUNT(*) c FROM prices WHERE discount_pct>0 AND ts>=?", (ts,))["c"]
    hid = _one("SELECT COUNT(*) c FROM notifications WHERE kind='hidden' AND created_at>=?", (ts,))["c"]
    sus = _one("SELECT COUNT(*) c FROM notifications WHERE kind='suspicious' AND created_at>=?", (ts,))["c"]
    rad = _one("SELECT COUNT(*) c FROM notifications WHERE tag LIKE '🎯%' AND created_at>=?", (ts,))["c"]
    tik = _one("SELECT COUNT(*) c FROM tickets WHERE created_at>=?", (ts,))["c"]
    rate = _one("SELECT AVG(rating) r FROM tickets WHERE rating>0")["r"] or 0.0
    ses = _one("SELECT COALESCE(SUM(total_items),0) i, COALESCE(SUM(errors_found),0) e FROM tester_sessions")
    acc = (1 - ses["e"] / ses["i"]) * 100 if ses["i"] else 100.0
    exp = _one("SELECT COUNT(*) c FROM users WHERE active_until>0 AND active_until<?", (db.now_ts(),))["c"]
    ret_rows = _q("SELECT user_id c FROM payments WHERE status='paid' GROUP BY user_id HAVING COUNT(*)>1")
    ret = len(ret_rows) / exp * 100 if exp else 0.0
    arppu = rev / paid if paid else 0.0
    year0 = int(datetime(datetime.now(cfg.MSK).year, 1, 1, tzinfo=cfg.MSK).timestamp())
    yrev = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM payments WHERE status='paid' AND created_at>=?", (year0,))["s"]
    yref = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM refunds WHERE status='done' AND created_at>=?", (year0,))["s"]
    ybase = yrev - yref
    txt = (
        "📊 ЦЕНТР АНАЛИТИКИ ВЛАДЕЛЬЦА\n"
        f"📅 Период: {_label(k)}\n━━━━━━━━━━━━━━━━━━━━\n"
        "👥 АУДИТОРИЯ И ПОДПИСКИ\n"
        f"• Всего юзеров: {users} (+{new} за период)\n"
        f"• 💎 Платных подписчиков: {paid} (конверсия: {conv:.1f}%)\n"
        f"• 🔄 Продлили подписку (Retention): {ret:.1f}%\n"
        f"• 🎁 По «Бонусу за друга»: {ref_clicks} переходов / {ref_paid} оплат\n"
        f"• 🔕 На паузе пушей: {muted} | Заблокировали бота: {blocked}\n"
        "💰 ФИНАНСЫ И БУХГАЛТЕРИЯ\n"
        f"• Валовая выручка: {rev:,.0f} ₽ (Сегодня: {revd:,.0f} ₽)\n"
        f"• Чистая прибыль (после налога и возвратов): {(rev - ref_sum) * (1 - rate_np):,.0f} ₽\n"
        f"• Средний чек (ARPPU): {arppu:,.0f} ₽\n"
        f"• ↩️ Возвраты: {ref_cnt} шт. на {ref_sum:,.0f} ₽\n"
        f"• 🧾 Чеков пробито: {rec_ok} (Непробитых: {rec_no})\n"
        f"• 🏛 Налог НПД {rate_np * 100:.0f}%: {(rev - ref_sum) * rate_np:,.0f} ₽ (Лимит года: {ybase / 1e6:.2f} / 2.4 млн ₽)\n"
        "🏪 МАГАЗИНЫ И ПАРСЕР\n"
        f"• 🟢 Активные: {st.get('active', 0)} | 🟡 Ожидающие: {st.get('expected', 0)}\n"
        f"• 🟠 Пауза: {st.get('paused', 0)} | ⏰ Будильники: {st.get('alarm', 0)} | 💥 Сломанные: {st.get('broken', 0)}\n"
        f"• Выполнение волн сегодня: {waves} | RAM: {_ram_pct()}%\n"
        "🔥 СКИДКИ И РАДАР\n"
        f"• Найдено честных скидок: {deals}\n"
        f"• ⚡️ Скрытых обвалов (белый ценник): {hid}\n"
        f"• ⚠️ Разоблачено липовых наценок: {sus}\n"
        f"• 🎯 Пушей «Радара» отправлено: {rad}\n"
        "👮 КОМАНДА И КАЧЕСТВО\n"
        f"• 🎧 Поддержка: {tik} тикетов | ⭐️ {rate:.2f} / 5.0\n"
        f"• 🧪 Точность ТСД: {acc:.1f}%")
    btns = [("Сегодня", "stats:p:d"), ("7 дней", "stats:p:7"),
            ("✅ 30 дней" if k == "30" else "30 дней", "stats:p:30"),
            ("✅ Всё время" if k == "all" else "Всё время", "stats:p:all")]
    btns += [("👥 Аудитория", "stats:s:aud"), ("💰 Финансы и Чеки", "stats:s:fin"),
             ("🏪 Магазины", "stats:s:stores"), ("🔥 Скидки и Радар", "stats:s:deals"),
             ("🎧 Поддержка", "stats:s:sup"), ("🧪 Тестировщики", "stats:s:test"),
             ("🛡 Админы", "stats:s:adm"), ("⚙️ Парсер и Симуляторы", "stats:s:sys"),
             ("📡 Массовый прозвон", "stats:s:call"), ("📥 Скачать Excel (.xlsx)", "stats:xlsx"),
             ("🔙 Назад в меню", "main:back")]
    await cb.message.edit_text(txt, reply_markup=kb._kb(btns, 2))
    await cb.answer()

@router.callback_query(F.data.startswith("stats:p:"))
async def sper(cb: CallbackQuery):
    db.sset(f"statsperiod:{cb.from_user.id}", cb.data.split(":")[2])
    await smain(cb)

@router.callback_query(F.data == "stats:s:sup")
async def ssup(cb: CallbackQuery):
    ts, k = _rng(cb.from_user.id)
    inc = _one("SELECT COUNT(*) c FROM tickets WHERE created_at>=?", (ts,))["c"]
    clo = _one("SELECT COUNT(*) c FROM tickets WHERE status='closed' AND created_at>=?", (ts,))["c"]
    work = _one("SELECT COUNT(*) c FROM tickets WHERE status='open'")["c"]
    fr = _one("SELECT AVG(first_reply_at-created_at) a FROM tickets WHERE first_reply_at IS NOT NULL")["a"] or 0
    cl = _one("SELECT AVG(closed_at-created_at) a FROM tickets WHERE closed_at IS NOT NULL")["a"] or 0
    avg = _one("SELECT AVG(rating) r FROM tickets WHERE rating>0")["r"] or 0.0
    dist = {r["rating"]: r["c"] for r in _q("SELECT rating, COUNT(*) c FROM tickets WHERE rating>0 GROUP BY rating")}
    tot_r = sum(dist.values()) or 1
    low = dist.get(1, 0) + dist.get(2, 0)
    a_thr = _one("SELECT COUNT(*) c FROM audit_log WHERE action='client_threshold'")["c"]
    a_cat = _one("SELECT COUNT(*) c FROM audit_log WHERE action='client_cats'")["c"]
    a_st = _one("SELECT COUNT(*) c FROM audit_log WHERE action='client_store_add'")["c"]
    a_rd = _one("SELECT COUNT(*) c FROM audit_log WHERE action='client_radar_add'")["c"]
    a_cp = _one("SELECT COUNT(*) c FROM audit_log WHERE action='compensation_3d'")["c"]
    ops = _q("""SELECT s.full_name, s.on_shift, COUNT(t.id) c, AVG(t.first_reply_at-t.created_at) fr, AVG(t.rating) r
        FROM staff s LEFT JOIN tickets t ON t.assigned_to=s.user_id WHERE s.role='operator' GROUP BY s.user_id""")
    lines = [f"🎧 ДЕТАЛЬНАЯ СТАТИСТИКА: ОПЕРАТОРЫ ПОДДЕРЖКИ\n📅 Период: {_label(k)}\n━━━━━━━━━━━━━━━━━━━━",
             f"📥 Поступило обращений: {inc}",
             f"✅ Закрыто: {clo} ({clo / inc * 100 if inc else 0:.1f}%) | ⏳ В работе сейчас: {work}",
             f"⏱ Среднее время первого ответа: {int(fr // 60)} мин {int(fr % 60)} сек",
             f"⏱ Среднее время до закрытия тикета: {int(cl // 60)} мин {int(cl % 60)} сек",
             f"⭐️ ОЦЕНКИ ПОЛЬЗОВАТЕЛЕЙ (Средняя: {avg:.2f} из 5.0):",
             f"• ⭐⭐⭐⭐⭐ (5): {dist.get(5, 0)} шт. ({dist.get(5, 0) / tot_r * 100:.1f}%)",
             f"• ⭐⭐⭐⭐ (4): {dist.get(4, 0)} шт. ({dist.get(4, 0) / tot_r * 100:.1f}%)",
             f"• ⭐⭐⭐ (3): {dist.get(3, 0)} шт. ({dist.get(3, 0) / tot_r * 100:.1f}%)",
             f"• ⭐⭐ / ⭐ (1–2): {low} шт. ({low / tot_r * 100:.1f}%)",
             "⚡️ Применение кнопок авто-помощи:",
             f"• Снизили порог / включили категории: {a_thr + a_cat} раз",
             f"• Настроили Радар / магазины клиенту: {a_rd + a_st} раз",
             f"• Выдали компенсацию +3 дня: {a_cp} раз",
             "🏆 Рейтинг операторов:"]
    for o in ops:
        mark = "🟢" if o["on_shift"] else "🔴"
        lines.append(f"{mark} {o['full_name']} — {o['c']} тикетов • ср. ответ {(o['fr'] or 0) / 60:.1f} мин • ⭐️ {o['r'] or 0:.2f}")
    await cb.message.edit_text("\n".join(lines),
        reply_markup=kb._kb([("📥 Выгрузить плохие оценки (1–3⭐)", "stats:badxlsx"), ("🔙 К общей статистике", "stats:main")]))
    await cb.answer()

@router.callback_query(F.data == "stats:badxlsx")
async def sbad(cb: CallbackQuery):
    rs = _q("SELECT id, user_id, rating, rating_comment, created_at FROM tickets WHERE rating BETWEEN 1 AND 3 ORDER BY id")
    rows = [(r["id"], r["user_id"], r["rating"], r["rating_comment"],
             datetime.fromtimestamp(r["created_at"], cfg.MSK).strftime("%d.%m.%Y")) for r in rs]
    buf = build_xlsx(["Тикет", "Клиент", "Оценка", "Комментарий", "Дата"], rows, "Плохие оценки")
    await cb.message.answer_document(BufferedInputFile(buf.getvalue(), filename="bad_ratings.xlsx"))
    await cb.answer()

@router.callback_query(F.data.startswith("stats:s:"))
async def sslice(cb: CallbackQuery):
    if cb.data == "stats:s:sup": return
    ts, k = _rng(cb.from_user.id)
    s = cb.data.split(":")[2]
    if s == "aud":
        rows = _q("SELECT city, COUNT(*) c FROM users GROUP BY city ORDER BY c DESC")
        txt = f"👥 АУДИТОРИЯ ({_label(k)})\n" + "\n".join(f"• {r['city']}: {r['c']}" for r in rows)
    elif s == "fin":
        rev = _one("SELECT COALESCE(SUM(amount_rub),0) s FROM payments WHERE status='paid' AND created_at>=?", (ts,))["s"]
        cnt = _one("SELECT COUNT(*) c FROM payments WHERE status='paid' AND created_at>=?", (ts,))["c"]
        rfn = _one("SELECT COUNT(*) c FROM refunds WHERE status='done' AND created_at>=?", (ts,))["c"]
        txt = f"💰 ФИНАНСЫ ({_label(k)})\nВыручка: {rev:,.0f} ₽\nПлатежей: {cnt}\nВозвратов: {rfn}"
    elif s == "stores":
        rows = _q("SELECT status, COUNT(*) c FROM stores GROUP BY status")
        txt = "🏪 МАГАЗИНЫ\n" + "\n".join(f"• {r['status']}: {r['c']}" for r in rows)
    elif s == "deals":
        d = _one("SELECT COUNT(*) c FROM prices WHERE discount_pct>0 AND ts>=?", (ts,))["c"]
        h = _one("SELECT COUNT(*) c FROM notifications WHERE kind='hidden' AND created_at>=?", (ts,))["c"]
        su = _one("SELECT COUNT(*) c FROM notifications WHERE kind='suspicious' AND created_at>=?", (ts,))["c"]
        ra = _one("SELECT COUNT(*) c FROM notifications WHERE tag LIKE '🎯%' AND created_at>=?", (ts,))["c"]
        txt = f"🔥 СКИДКИ ({_label(k)})\nЧестных: {d}\n⚡️ Обвалов: {h}\n⚠️ Разоблачено: {su}\n🎯 Радар-пушей: {ra}"
    elif s == "test":
        rows = _q("""SELECT s.full_name, COALESCE(SUM(t.total_items),0) i, COALESCE(SUM(t.errors_found),0) e
            FROM staff s LEFT JOIN tester_sessions t ON t.tester_id=s.user_id WHERE s.role='tester' GROUP BY s.user_id""")
        txt = "🧪 ТЕСТИРОВЩИКИ\n" + "\n".join(
            f"• {r['full_name']}: {r['i']} товаров, {r['e']} ошибок, точность {(1 - r['e'] / r['i']) * 100 if r['i'] else 100:.1f}%"
            for r in rows)
    elif s == "adm":
        act = _one("SELECT COUNT(*) c FROM audit_log WHERE actor_role='admin' AND ts>=?", (ts,))["c"]
        fail = _one("SELECT COUNT(*) c FROM audit_log WHERE action LIKE 'code_fail%' AND ts>=?", (ts,))["c"]
        bans = _one("SELECT COUNT(*) c FROM code_bans")["c"]
        txt = f"🛡 АДМИНЫ ({_label(k)})\nДействий: {act}\nОшибок кодов: {fail}\nБанов: {bans}"
    elif s == "sys":
        wv = _one("SELECT COUNT(*) c FROM wave_runs")["c"]
        tq = _one("SELECT COUNT(*) c FROM task_queue WHERE status='pending'")["c"]
        cr = _one("SELECT COUNT(*) c FROM crash_log")["c"]
        sm = _one("SELECT COUNT(*) c FROM sim_runs")["c"]
        txt = f"⚙️ ПАРСЕР И СИМУЛЯТОРЫ\nВолн: {wv} | RAM: {_ram_pct()}%\nОчередь задач: {tq}\nКрашей: {cr}\nСимуляций: {sm}"
    else:
        txt = "📡 Массовый прозвон: раздел заполнится после первого прозвона."
    await cb.message.edit_text(txt, reply_markup=kb._kb([("🔙 К общей статистике", "stats:main")]))
    await cb.answer()

@router.callback_query(F.data == "stats:xlsx")
async def sxlsx(cb: CallbackQuery):
    ts, k = _rng(cb.from_user.id)
    rows = [(r["name"], r["c"]) for r in _q("""SELECT 'users' name, COUNT(*) c FROM users
        UNION ALL SELECT 'paid', COUNT(*) FROM payments WHERE status='paid' AND created_at>=?
        UNION ALL SELECT 'revenue', COALESCE(SUM(amount_rub),0) FROM payments WHERE status='paid' AND created_at>=?
        UNION ALL SELECT 'refunds', COALESCE(SUM(amount_rub),0) FROM refunds WHERE status='done' AND created_at>=?
        UNION ALL SELECT 'deals', COUNT(*) FROM prices WHERE discount_pct>0 AND ts>=?
        UNION ALL SELECT 'tickets', COUNT(*) FROM tickets WHERE created_at>=?""", (ts, ts, ts, ts, ts))]
    buf = build_xlsx(["Метрика", "Значение"], rows, f"Статистика {_label(k)}")
    await cb.message.answer_document(BufferedInputFile(buf.getvalue(), filename="stats.xlsx"))
    await cb.answer()
