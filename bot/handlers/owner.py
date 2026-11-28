# bot/handlers/owner.py v2.0 CANON — Мои уведомления с кнопками под алертами + смена роли (владелец/админ)
from aiogram import Router, F
from aiogram.types import CallbackQuery
from core import db
from bot import keyboards as kb
from bot.handlers.start import role_of, show_main

router = Router()

@router.callback_query(F.data == "owner:alerts")
async def oalerts(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    rows = db.fetch_unacked_alerts(10)
    if not rows:
        await cb.message.edit_text("🔔 Новых уведомлений нет.", reply_markup=kb.back("main:back")); await cb.answer(); return
    lines = [f"{'🚨 ОЧЕНЬ СРОЧНО! ' if r['critical'] else ''}{r['text']}" for r in rows]
    btns = []
    for r in rows:
        btns += [(f"✅ Прочитано #{r['id']}", f"owner:ack:{r['id']}")]
        if r["store_id"]:
            btns += [(f"✅ Обработан {r['store_id']}", f"stores:done"), (f"⏸ Пауза {r['store_id']}", f"stores:pause:this"),
                     (f"👁 Карточка {r['store_id']}", f"stores:card:{r['store_id']}")]
    btns.append(("🔙 Назад", "main:back"))
    await cb.message.edit_text("🔔 МОИ УВЕДОМЛЕНИЯ:\n" + "\n\n".join(lines), reply_markup=kb._kb(btns, 1))
    await cb.answer()

@router.callback_query(F.data.startswith("owner:ack:"))
async def oack(cb: CallbackQuery):
    db.ack_alert(int(cb.data.split(":")[2]), cb.from_user.id)
    await cb.answer("✅ Прочитано"); await oalerts(cb)

@router.callback_query(F.data.in_({"owner:switch", "admin:switch"}))
async def oswitch(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text("🔄 Сменить роль (интерфейс роли откроется, возврат — кнопкой ниже):",
                               reply_markup=kb._kb([("🎧 Оператор поддержки", "owner:as:operator"), ("🧪 Полевой тестировщик", "owner:as:tester")]))
    await cb.answer()

@router.callback_query(F.data.startswith("owner:as:"))
async def oas(cb: CallbackQuery):
    role = cb.data.split(":")[2]
    db.sset(f"actas:{cb.from_user.id}", role)
    await cb.message.edit_text(f"Вы в роли: {role}. Меню ниже:", reply_markup=kb.main_menu(role, on_shift=True))
    await cb.message.answer("🔄 Вернуться в свою роль:", reply_markup=kb._kb([("🔄 Сменить роль обратно", "owner:back")]))
    await cb.answer()

@router.callback_query(F.data == "owner:back")
async def oback(cb: CallbackQuery):
    db.sset(f"actas:{cb.from_user.id}", "")
    await show_main(cb.bot, cb.from_user.id)
    await cb.answer()
