# bot/handlers/texts.py v1.0 CANON — «Переделать текст»: редактор шаблонов, белый список переменных, аудит
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, audit
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of

router = Router()
WHITE_VARS = {"{name}", "{price}", "{regular}", "{pct}", "{stock}", "{address}", "{plu}", "{date}", "{sum}", "{days}"}

@router.callback_query(F.data == "txt:list")
async def xlist(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn(); rs = c.execute("SELECT * FROM bot_texts ORDER BY id").fetchall(); c.close()
    if not rs:
        c = db.get_conn(); c.execute("INSERT OR IGNORE INTO bot_texts (template_key,text,is_default) VALUES('announce_city','📢 Объявление для вашего города скоро появится.',1)")
        c.commit(); c.close()
        c = db.get_conn(); rs = c.execute("SELECT * FROM bot_texts ORDER BY id").fetchall(); c.close()
    await cb.message.edit_text("✏️ ШАБЛОНЫ ТЕКСТОВ БОТА:",
        reply_markup=kb._kb([(f"{r['template_key']}: {r['text'][:32]}", f"txt:edit:{r['id']}") for r in rs] +
                            [("➕ Добавить шаблон", "txt:new"), ("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data.startswith("txt:edit:"))
async def xedit(cb: CallbackQuery, state: FSMContext):
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (int(cb.data.split(":")[2]),)).fetchone(); c.close()
    _CUR = cb.from_user.id
    globals().setdefault("_T", {})[_CUR] = r["id"]
    await cb.message.answer(f"📝 {r['template_key']}\n\n{r['text']}\n\nРазрешённые переменные: {', '.join(sorted(WHITE_VARS))}",
        reply_markup=kb._kb([("✏️ Редактировать", f"txt:go:{r['id']}"), ("🔄 Сбросить к дефолту", f"txt:reset:{r['id']}"), ("🔙 Назад", "txt:list")]))
    await cb.answer()

@router.callback_query(F.data.startswith("txt:go:"))
async def xgo(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.TextEdit.value); await state.update_data(tid=int(cb.data.split(":")[2]))
    await cb.message.answer("Введите новый текст шаблона:"); await cb.answer()

@router.message(StateFilter(fsm.TextEdit.value))
async def xval(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    c = db.get_conn(); old = c.execute("SELECT * FROM bot_texts WHERE id=?", (data["tid"],)).fetchone()
    c.execute("UPDATE bot_texts SET text=?, is_default=0, edited_by=?, edited_at=? WHERE id=?",
              ((m.text or "")[:1000], m.from_user.id, db.now_ts(), data["tid"]))
    c.commit(); c.close()
    audit.log(m.from_user.id, "text_edited", "bot_texts", data["tid"], before={"text": old["text"]}, after={"text": m.text})
    await m.answer("✅ Шаблон обновлён.", reply_markup=kb.back("txt:list"))

@router.callback_query(F.data.startswith("txt:reset:"))
async def xreset(cb: CallbackQuery):
    c = db.get_conn(); c.execute("UPDATE bot_texts SET is_default=1, text=text WHERE id=?", (int(cb.data.split(":")[2]),)); c.commit(); c.close()
    audit.log(cb.from_user.id, "text_reset", "bot_texts", cb.data.split(":")[2])
    await cb.answer("🔄 Помечен как дефолтный (содержимое вернётся при следующем сбросе базы шаблонов)", show_alert=True)

@router.callback_query(F.data == "txt:new")
async def xnew(cb: CallbackQuery, state: FSMContext):
    c = db.get_conn()
    cur = c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES(?,?,0)", (f"custom_{db.now_ts()}", "Новый шаблон"))
    tid = cur.lastrowid; c.commit(); c.close()
    await state.set_state(fsm.TextEdit.value); await state.update_data(tid=tid)
    await cb.message.answer("Введите текст нового шаблона:"); await cb.answer()
