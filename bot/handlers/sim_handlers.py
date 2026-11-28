# bot/handlers/sim_handlers.py v1.0 CANON — меню симуляторов у владельца/админа
import asyncio
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, BufferedInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter
from core import db
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of
from sim import bots, discounts, store_status, cleanup
from utils import media
from utils.barcode import code128_png

router = Router()

def _ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

@router.callback_query(F.data == "sim:main")
async def smain(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text("🎛 СИМУЛЯТОРЫ (изолировано is_sim=1, реальные подписчики не получают):", reply_markup=kb.sim_kb())
    await cb.answer()

@router.callback_query(F.data == "sim:bots")
async def sbots(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Sim.count)
    await cb.message.edit_text("🤖 Сколько виртуальных юзеров (500–2000) и на сколько секунд? Формат: 500 120"); await cb.answer()

@router.message(StateFilter(fsm.Sim.count))
async def sbots_val(m: Message, state: FSMContext):
    await state.clear()
    try:
        n, sec = map(int, (m.text or "500 120").split())
    except ValueError:
        await m.answer("Формат: 500 120"); return
    wait = await m.answer(f"🧪 Стресс-тест {n} юзеров на {sec} сек запущен…")
    rep = await bots.run_bots(n, sec)
    raws = [code128_png(str(4000000 + i)).getvalue() for i in range(9)]
    coll = media.collage_3x3(raws)
    for uid in discounts.sim_users():
        await m.bot.send_photo(uid, BufferedInputFile(coll.getvalue(), filename="sim.jpg"),
                               caption="🎭 Контрольный пакет симуляции (альбом 3×3):")
    txt = (f"🧪 ОТЧЁТ СТРЕСС-ТЕСТА НАГРУЗКИ ({rep['n']} виртуальных юзеров • {sec} сек)\n"
           f"⚡️ Всего выполнено действий: {rep['clicks']} кликов ({rep['cps']} клик/сек)\n"
           f"Одновременных нажатий на одну кнопку: {rep['same']}\n"
           f"⏱ Среднее время отклика бота: {rep['avg']} сек (Макс: {rep['mx']} сек)\n"
           f"💾 Пиковая нагрузка RAM: {rep['ram']}% 🟢\n"
           f"🔒 Ошибок блокировки БД (database is locked): {rep['locked']} ✅\n"
           f"🚨 Ошибок генерации картинок / Python: {rep['errs']} ✅\n"
           f"💡 Вывод: {rep['bottleneck'] or 'система держит пиковую нагрузку без зависаний'}")
    await wait.edit_text(txt)

@router.callback_query(F.data == "sim:deals")
async def sdeals(cb: CallbackQuery):
    await cb.message.edit_text("🎛 Симулятор скидок (5 сценариев):",
        reply_markup=kb._kb([("🔥 Массовая волна / альбом 3×3", "sim:d:wave"), ("⚡️ Скрытый обвал / белый ценник", "sim:d:hidden"),
                             ("🎯 Радар + пополнение остатка", "sim:d:radar"), ("💥 Поломка магазина", "sim:d:break"),
                             ("🔙 Назад", "sim:main")]))
    await cb.answer()

@router.callback_query(F.data.startswith("sim:d:"))
async def sdeal(cb: CallbackQuery):
    k = cb.data.split(":")[2]
    if k == "wave": n = discounts.scenario_wave(); msg = f"✅ Волна из {n} сим-скидок ушла сим-пользователям"
    elif k == "hidden": discounts.scenario_hidden(); msg = "✅ Скрытый обвал -90% отправлен"
    elif k == "radar": discounts.scenario_radar(); msg = "✅ Радар + пополнение отправлены"
    else: discounts.scenario_break(); msg = "💥 Поломка симулирована, алерт ушёл"
    await cb.answer(msg, show_alert=True)

@router.callback_query(F.data == "sim:store")
async def sstore(cb: CallbackQuery):
    s = store_status.ensure()
    await cb.message.edit_text(f"🏪 Виртуальный магазин [SIM-01] | статус: {s['status']}", reply_markup=kb.sim_store_kb())
    await cb.answer()

@router.callback_query(F.data.startswith("sim:s:"))
async def sstrig(cb: CallbackQuery):
    st = store_status.trigger(cb.data.split(":")[2])
    await cb.answer(f"Переход выполнен, новый статус: {st}", show_alert=True)
    await sstore(cb)

@router.callback_query(F.data == "sim:clean")
async def sclean(cb: CallbackQuery):
    n = cleanup.clean()
    await cb.answer(f"🧹 Удалено сим-записей: {n}", show_alert=True)
