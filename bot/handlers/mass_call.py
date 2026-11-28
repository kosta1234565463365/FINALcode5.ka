# bot/handlers/mass_call.py v1.0 CANON — прозвон: барьер, бегущая строка, сводка, ТОП-3, смена процента
import asyncio, json
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter
from core import db, tasks
from core.config import CALL_BARRIER_S, CALL_TAIL_S
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of

router = Router()

def _ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

def _summary(city, pct):
    raw = db.sget(f"call_data:{city}", "[]")
    try: data = json.loads(raw)
    except Exception: data = []
    items = [d for d in data if d["pct"] >= pct]
    buckets = {"30": 0, "50": 0, "70": 0, "90": 0}
    per_store = {}
    for d in items:
        p = d["pct"]
        k = "90" if p >= 90 else "70" if p >= 70 else "50" if p >= 50 else "30"
        buckets[k] += 1
        per_store.setdefault(d["store"], {"n": 0, "max": 0, "addr": d["addr"]})
        per_store[d["store"]]["n"] += 1
        per_store[d["store"]]["max"] = max(per_store[d["store"]]["max"], p)
    nstores = len(per_store) or 1
    st = {r["status"]: r["c"] for r in db._q("SELECT status, COUNT(*) c FROM stores WHERE city=? GROUP BY status", city)} if hasattr(db, "_q") else {}
    c = db.get_conn()
    st = {r["status"]: r["c"] for r in c.execute("SELECT status, COUNT(*) c FROM stores WHERE city=? GROUP BY status", (city,)).fetchall()
          }
    total_stores = c.execute("SELECT COUNT(*) c FROM stores WHERE city=?", (city,)).fetchone()["c"]; c.close()
    top = sorted(per_store.items(), key=lambda kv: -kv[1]["n"])[:3]
    lines = [f"📊 ИТОГИ МАССОВОГО ПРОЗВОНА ({total_stores} магазинов {city})", f"ПРОЦЕНТ: {pct}",
             f"🟢 Рабочих: {st.get('active', 0) + st.get('expected', 0)} | 💥 Сломанных/пустых: {st.get('broken', 0)} | ⏰ Будильники: {st.get('alarm', 0)}",
             f"📦 Всего акционных товаров (от {pct}%): {len(items)} шт.",
             f"📈 В среднем на 1 магазин: {len(items) // nstores}",
             "🔥 Разбивка по глубине скидок (суммарно по сети):",
             f"• Скидки 30%–49%: {buckets['30']} шт. (в среднем ~{buckets['30'] // nstores} на магазин)",
             f"• Скидки 50%–69%: {buckets['50']} шт. (в среднем ~{buckets['50'] // nstores} на магазин)",
             f"• Скидки 70%–89%: {buckets['70']} шт. (в среднем ~{buckets['70'] / nstores:.1f} на магазин)",
             f"• Скидки от 90%+: {buckets['90']} шт.",
             f"🏆 ТОП-3 самых «жирных» магазина {city} прямо сейчас:"]
    for sid, v in top:
        lines.append(f"[{sid}] {v['addr']} — {v['n']} скидок (макс. -{v['max']:.0f}%)")
    return "\n".join(lines)

@router.callback_query(F.data == "call:main")
async def cmain(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn(); rs = c.execute("SELECT DISTINCT city FROM stores ORDER BY city").fetchall(); c.close()
    await cb.message.edit_text("📡 МАССОВЫЙ ПРОЗВОН\nВыберите город (внимание: все каталоги и задачи встанут на барьер):",
                               reply_markup=kb._kb([(r["city"], f"call:city:{r['city']}") for r in rs] + [("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data.startswith("call:city:"))
async def ccity(cb: CallbackQuery):
    city = cb.data.split(":", 2)[2]
    await cb.message.answer(f"📡 Прозвонить все магазины {city}?\nБарьер: остановка каталогов + {CALL_BARRIER_S} сек проверки активности.",
                            reply_markup=kb.confirm_kb(f"call:go:{city}", "call:main"))
    await cb.answer()

@router.callback_query(F.data.startswith("call:go:"))
async def cgo(cb: CallbackQuery):
    city = cb.data.split(":", 2)[2]
    tasks.barrier_on()
    tasks.enqueue("mass_call", {"city": city, "pct": 30}, priority=tasks.P_CALL)
    m = await cb.message.answer(f"⏳ Проверка активности… {CALL_BARRIER_S} сек")
    asyncio.create_task(_progress(cb.bot, cb.from_user.id, m.message_id, city))
    await cb.answer()

async def _progress(bot, uid, msg_id, city):
    await asyncio.sleep(CALL_BARRIER_S)
    while True:
        raw = db.sget(f"call_progress:{city}", "")
        if not raw:
            await asyncio.sleep(2); continue
        try: p = json.loads(raw)
        except Exception: await asyncio.sleep(2); continue
        if p.get("status") == "done": break
        eta = p.get("eta", 0)
        try: await bot.edit_message_text(f"📡 ПРОЗВОН {city}: {p.get('pct', 0)}% | осталось ~{eta // 60} мин {eta % 60} сек | {p.get('done')}/{p.get('total')}",
                                         chat_id=uid, message_id=msg_id)
        except Exception: pass
        await asyncio.sleep(3)
    await asyncio.sleep(CALL_TAIL_S)
    tasks.barrier_off()
    txt = _summary(city, 30)
    try: await bot.edit_message_text(txt, chat_id=uid, message_id=msg_id,
                                     reply_markup=kb._kb([("✏️ Изменить процент", f"call:pct:{city}"), ("🔙 В меню", "main:back")]))
    except Exception: await bot.send_message(uid, txt, reply_markup=kb._kb([("✏️ Изменить процент", f"call:pct:{city}"), ("🔙 В меню", "main:back")]))

@router.callback_query(F.data.startswith("call:pct:"))
async def cpct(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.MassCall.percent); await state.update_data(city=cb.data.split(":", 2)[2])
    await cb.message.answer("Введите новый процент (10–90):"); await cb.answer()

@router.message(StateFilter(fsm.MassCall.percent))
async def cpct_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    try: pct = max(10, min(90, int(m.text.strip())))
    except ValueError: await m.answer("Нужно число 10–90"); return
    await m.answer(_summary(data["city"], pct),
                   reply_markup=kb._kb([("✏️ Изменить процент", f"call:pct:{data['city']}"), ("🔙 В меню", "main:back")]))
