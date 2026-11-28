# bot/handlers/tariffs.py v1.0 CANON — редактор тарифов: только Владелец, snapshot-версии купленных
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, audit
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of

router = Router()
_EDIT, _STAGE = {}, {}

@router.callback_query(F.data == "tar:list")
async def tlist(cb: CallbackQuery):
    if role_of(cb.from_user.id) != "owner": await cb.answer("Только Владелец", show_alert=True); return
    c = db.get_conn(); rows = c.execute("SELECT * FROM tariffs ORDER BY id").fetchall(); c.close()
    await cb.message.edit_text("⚙️ ТАРИФЫ (🟢 активен / 🔴 скрыт):", reply_markup=kb.tariffs_kb(rows)); await cb.answer()

@router.callback_query(F.data == "tar:new")
async def tnew(cb: CallbackQuery):
    c = db.get_conn()
    cur = c.execute("INSERT INTO tariffs (name,price_rub,duration_days,max_stores,max_radars,is_active,version,created_at) VALUES('🆕 Новый тариф',0,30,15,5,0,1,?)", (db.now_ts(),))
    tid = cur.lastrowid; c.commit(); c.close()
    audit.log(cb.from_user.id, "tariff_created", "tariff", tid)
    await _show(cb, tid); await cb.answer()

@router.callback_query(F.data.startswith("tar:edit:"))
async def tedit(cb: CallbackQuery):
    await _show(cb, int(cb.data.split(":")[2]))

async def _show(cb, tid):
    _EDIT[cb.from_user.id] = tid; _STAGE.setdefault(cb.from_user.id, {})
    c = db.get_conn(); t = c.execute("SELECT * FROM tariffs WHERE id=?", (tid,)).fetchone(); c.close()
    st = _STAGE[cb.from_user.id]
    txt = (f"⚙️ ТАРИФ #{tid}\nНазвание: {st.get('name', t['name'])}\nЦена: {st.get('price', t['price_rub'])} ₽\n"
           f"Срок: {st.get('days', t['duration_days'])} дн.\nМагазинов: {st.get('stores', t['max_stores'])}\n"
           f"Радаров: {st.get('radars', t['max_radars'])}\nСтатус: {'🟢' if t['is_active'] else '🔴'} | версия {t['version']}")
    await cb.message.edit_text(txt, reply_markup=kb.tariff_edit_kb()); await cb.answer()

@router.callback_query(F.data.startswith("tar:f:"))
async def tf(cb: CallbackQuery, state: FSMContext):
    field = cb.data.split(":")[2]
    await state.set_state(getattr(fsm.TariffEdit, field)); await state.update_data(tid=_EDIT[cb.from_user.id], field=field)
    prompts = {"name": "Название (любое, с эмодзи):", "price": "Цена в рублях:", "days": "Срок в днях (30/60/90/365/своё):",
               "stores": "Лимит магазинов (15/50/9999=безлимит):", "radars": "Лимит радаров (5/10/9999=безлимит):"}
    await cb.message.answer(prompts[field]); await cb.answer()

@router.message(StateFilter(fsm.TariffEdit.name, fsm.TariffEdit.price, fsm.TariffEdit.days, fsm.TariffEdit.stores, fsm.TariffEdit.radars))
async def tf_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    f = data["field"]; v = (m.text or "").strip()
    if f != "name":
        try: v = int(v)
        except ValueError: await m.answer("Нужно число"); return
    _STAGE.setdefault(m.from_user.id, {})[f] = v
    await m.answer("Принято. Нажмите «💾 Сохранить и опубликовать».", reply_markup=kb.back("tar:back"))

@router.callback_query(F.data == "tar:back")
async def tback(cb: CallbackQuery):
    await _show(cb, _EDIT[cb.from_user.id])

@router.callback_query(F.data == "tar:save")
async def tsave(cb: CallbackQuery):
    tid = _EDIT[cb.from_user.id]; st = _STAGE.pop(cb.from_user.id, {})
    c = db.get_conn(); t = c.execute("SELECT * FROM tariffs WHERE id=?", (tid,)).fetchone()
    before = dict(t)
    name = st.get("name", t["name"]); price = int(st.get("price", t["price_rub"]))
    days = int(st.get("days", t["duration_days"])); stores = int(st.get("stores", t["max_stores"]))
    radars = int(st.get("radars", t["max_radars"]))
    c.execute("UPDATE tariffs SET name=?,price_rub=?,duration_days=?,max_stores=?,max_radars=?,is_active=1,version=version+1 WHERE id=?",
              (name, price, days, stores, radars, tid))
    c.commit(); c.close()
    audit.log(cb.from_user.id, "tariff_published", "tariff", tid, before=before, after={"name": name, "price": price, "days": days})
    await cb.answer("💾 Сохранено и опубликовано: купленные подписки живут по старой версии до конца срока", show_alert=True)
    await tlist(cb)

@router.callback_query(F.data == "tar:hide")
async def thide(cb: CallbackQuery):
    tid = _EDIT[cb.from_user.id]
    c = db.get_conn(); c.execute("UPDATE tariffs SET is_active=0 WHERE id=?", (tid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "tariff_hidden", "tariff", tid)
    await cb.answer("🔴 Скрыт"); await tlist(cb)

@router.callback_query(F.data == "tar:del")
async def tdel(cb: CallbackQuery):
    tid = _EDIT[cb.from_user.id]
    c = db.get_conn()
    n = c.execute("SELECT COUNT(*) c FROM subscriptions WHERE tariff_id=? AND ends_at>?", (tid, db.now_ts())).fetchone()["c"]
    if n:
        c.close(); await cb.answer("Нельзя удалить: есть активные подписки", show_alert=True); return
    c.execute("DELETE FROM tariffs WHERE id=?", (tid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "tariff_deleted", "tariff", tid)
    await cb.answer("🗑 Удалён"); await tlist(cb)
