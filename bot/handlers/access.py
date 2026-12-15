# bot/handlers/access.py v1.0 CANON — коды (только владелец), выдача ролей, сотрудники, история
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of
from bot.handlers import filters as fl

router = Router()

class A(StatesGroup):
    username = State(); fullname = State(); storelink = State()

@router.callback_query(F.data == "access:main")
async def amain(cb: CallbackQuery):
    role = role_of(cb.from_user.id)
    if role not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    btns = ([("🔢 Коды", "access:codes")] if role == "owner" else []) + \
           [("🎫 Выдать доступ", "access:grant"), ("👥 Сотрудники", "access:staff"), ("🔙 Назад", "main:back")]
    await cb.message.edit_text("🔑 ДОСТУПЫ:", reply_markup=kb._kb(btns)); await cb.answer()

@router.callback_query(F.data == "access:codes")
async def acodes(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Коды видит только Владелец", show_alert=True); return
    await cb.message.edit_text("🔢 Коды (7 знаков, 24 ч, одноразовые; показывает только Владелец):", reply_markup=kb.codes_kb())
    await cb.answer()

@router.callback_query(F.data.startswith("access:code:"))
async def acode(cb: CallbackQuery, state: FSMContext):
    action = "pause" if cb.data.endswith("pause") else "del"
    c = db.get_conn(); admins = c.execute("SELECT * FROM staff WHERE role='admin' AND is_active=1").fetchall(); c.close()
    if not admins: await cb.answer("Нет админов", show_alert=True); return
    await state.set_state(A.storelink); await state.update_data(action=action, admin=admins[0]["user_id"])
    await cb.message.edit_text(f"Для какого магазина код «{action}»? Пришлите ссылку или код:",
                               reply_markup=kb._kb([(f"{r['full_name']}", f"access:codeadm:{r['user_id']}") for r in admins] + [("🔙 Назад", "access:codes")]))
    await cb.answer()

@router.callback_query(F.data.startswith("access:codeadm:"))
async def acodeadm(cb: CallbackQuery, state: FSMContext):
    await state.update_data(admin=int(cb.data.split(":")[2]))
    await cb.message.edit_text("Теперь пришлите ссылку или код магазина:"); await cb.answer()

@router.message(StateFilter(A.storelink))
async def astore(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    s = fl.find_store(m.text or "")
    if not s: await m.answer("Магазин не найден, пожалуйста попробуйте отправить еще раз."); return
    code = db.gen_code(s["store_id"], data["action"], data["admin"])
    audit.log(m.from_user.id, f"code_gen_{data['action']}", "store", s["store_id"])
    if not code:
        await m.answer("Лимит: 10 кодов в день."); return
    await m.answer(f"🔢 Код для админа на «{data['action']}» магазина {s['store_id']}:\n<code>{code}</code>\nДействует 24 ч, 1 раз. Передайте админу вне бота.")

@router.callback_query(F.data == "access:grant")
async def agrant(cb: CallbackQuery, state: FSMContext):
    await state.set_state(A.username)
    await cb.message.edit_text("Введите юзернейм:"); await cb.answer()

@router.message(StateFilter(A.username))
async def auname(m: Message, state: FSMContext):
    un = (m.text or "").strip().lstrip("@")
    c = db.get_conn(); u = c.execute("SELECT * FROM users WHERE username=?", (un,)).fetchone(); c.close()
    if not u:
        await m.answer("Пользователь не найден. Пусть сначала нажмёт /start."); return
    await state.set_state(A.fullname); await state.update_data(uid=u["user_id"])
    await m.answer("Введите имя и фамилию:")

@router.message(StateFilter(A.fullname))
async def afname(m: Message, state: FSMContext):
    data = await state.get_data()
    await state.update_data(fullname=(m.text or "").strip())
    role = role_of(m.from_user.id)
    await m.answer(f"Выдать {data['fullname']}:", reply_markup=kb.grant_kb(role == "owner"))

@router.callback_query(F.data.startswith("access:role:"))
async def arole(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data(); await state.clear()
    r = cb.data.split(":")[2]; my = role_of(cb.from_user.id)
    if r in ("admin", "accountant", "sim") and my != "owner":
        await cb.answer("Эту роль выдаёт только Владелец", show_alert=True); return
    c = db.get_conn(); u = c.execute("SELECT * FROM users WHERE user_id=?", (data["uid"],)).fetchone(); c.close()
    db.set_staff_role(data["uid"], r, data["fullname"], u["username"], cb.from_user.id)
    audit.log(cb.from_user.id, f"role_grant_{r}", "staff", data["uid"])
    await cb.bot.send_message(data["uid"], f"✅ Вам выдана роль: {r} (кем: {cb.from_user.full_name}). Нажмите /start.")
    await cb.answer("✅ Роль выдана", show_alert=True)

@router.callback_query(F.data == "access:staff")
async def astaff(cb: CallbackQuery):
    rows = db.list_staff()
    await cb.message.edit_text("Выберите сотрудника:", reply_markup=kb.pick_staff_kb(rows, "access:prof")); await cb.answer()

@router.callback_query(F.data.startswith("access:prof:"))
async def aprof(cb: CallbackQuery):
    uid = int(cb.data.split(":")[2])
    st = db.get_staff(uid)
    if not st: await cb.answer("Нет сотрудника", show_alert=True); return
    await cb.message.answer(f"👤 {st['full_name']}\nДолжность: {st['role']}\nЮзернейм: @{st['username']}",
                            reply_markup=kb._kb([("📜 Посмотреть историю действий", f"access:hist:{uid}"), ("🔙 Назад", "access:staff")]))
    await cb.answer()

@router.callback_query(F.data.startswith("access:hist:"))
async def ahist(cb: CallbackQuery):
    uid = int(cb.data.split(":")[2])
    from core.audit import history
    rows = history(uid, 30)
    txt = "📜 История действий:\n" + "\n".join(f"{r['ts']} | {r['action']} | {r['object_type']}:{r['object_id']}" for r in rows) or "пусто"
    await cb.message.answer(txt, reply_markup=kb.back("access:staff")); await cb.answer()
