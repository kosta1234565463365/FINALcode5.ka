# bot/handlers/fixes.py v1.1 — патч-раутер: каталоги, мёртвые кнопки, карточки из очереди,
# устойчивые Статистика/Фильтры/Програмирование, возврат роли, корректный «Переделать текст»
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, BufferedInputFile, Message
from aiogram.fsm.context import FSMContext

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, cards, fsm
from bot.handlers.start import role_of, show_main
from bot.handlers import testing as TST
from bot.handlers import filters as fl
from bot.handlers import stats as ST
from bot.handlers import programming as PR

router = Router()      # ПЕРВЫМ
router_tail = Router() # ПОСЛЕДНИМ
CAT_NAMES = [c.split(" ", 1)[1] for c in kb.CATS]
OFF = "!"
_T = {}
DEFAULTS = {"announce_city": "📢 Объявление для вашего города скоро появится."}

def _cats_raw(u):
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    return [] if raw == [OFF] else raw

async def _safe(cb, fn):
    try:
        await fn(cb)
    except Exception as e:
        try: await cb.message.answer(f"⚠️ Ошибка раздела: {type(e).__name__}: {e}")
        except Exception: pass
        try: await cb.answer()
        except Exception: pass

# --- устойчивые входы в разделы (ошибка показывается, а не тишина) ---
@router.callback_query(F.data == "stats:main")
async def stats_main(cb: CallbackQuery):
    await _safe(cb, ST.smain)

@router.callback_query(F.data == "filt:main")
async def filt_main(cb: CallbackQuery):
    await _safe(cb, fl.fmain)

@router.callback_query(F.data == "prog:main")
async def prog_main(cb: CallbackQuery):
    await _safe(cb, PR.pmain)

# --- каталоги Искателя: ✅ корректно ---
@router.callback_query(F.data == "user:cats")
async def cats(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    on = _cats_raw(u)
    marked = [c for c in kb.CATS if c.split(" ", 1)[1] in on]
    await cb.message.edit_text("📂 Каталоги Искателя (тап — вкл/выкл):", reply_markup=kb.cats_kb(marked))
    await cb.answer()

@router.callback_query(F.data.startswith("user:cat:"))
async def cat_toggle(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    raw = _cats_raw(u); name = CAT_NAMES[int(cb.data.split(":")[2])]
    if name in raw: raw.remove(name)
    else: raw.append(name)
    db.set_user_field(cb.from_user.id, "cats_on", ",".join(raw or [OFF]))
    await cb.answer(); await cats(cb)

@router.callback_query(F.data == "user:cats:off")
async def cats_off(cb: CallbackQuery):
    db.set_user_field(cb.from_user.id, "cats_on", OFF)
    await cb.answer("Все каталоги выключены"); await cats(cb)

# --- мёртвые «Назад» ---
@router.callback_query(F.data == "stores:net")
async def stores_net(cb: CallbackQuery):
    await cb.message.edit_text(fl.banner(cb.from_user.id) + "🟣 Пятёрочка:", reply_markup=kb.stores_net_kb())
    await cb.answer()

@router.callback_query(F.data == "tester:list")
async def tester_list(cb: CallbackQuery):
    if cb.from_user.id in TST._SESS:
        await TST.glist(cb)
    else:
        await cb.answer("Сессия не найдена, начните тестирование заново", show_alert=True)

# --- «👁 Карточка» под ошибкой ---
@router.callback_query(F.data == "test:card")
async def test_card(cb: CallbackQuery):
    eid = TST._CURR.get(("err", cb.from_user.id))
    if not eid: await cb.answer("Нет обращения", show_alert=True); return
    c = db.get_conn(); e = c.execute("SELECT * FROM user_errors WHERE id=?", (eid,)).fetchone(); c.close()
    p = db.last_price(e["store_id"], e["plu"]) if e["store_id"] and e["plu"] else None
    if not p: await cb.answer("Нет данных товара", show_alert=True); return
    txt = cards.tester_card(e["name"] or p["name"], p["stock"], p["regular"], p["price"], "неизвестно", p["promo_type"] or "нет", e["plu"])
    await cb.message.answer(txt, reply_markup=kb.tester_card_kb(e["plu"]))
    await cb.answer()

# --- открыть возврат из списка ---
@router.callback_query(F.data.startswith("acc:ref:"))
async def acc_ref(cb: CallbackQuery):
    rid = int(cb.data.split(":")[2])
    c = db.get_conn(); r = c.execute("SELECT * FROM refunds WHERE id=?", (rid,)).fetchone()
    p = c.execute("SELECT * FROM payments WHERE id=?", (r["payment_id"],)).fetchone() if r else None
    c.close()
    if not r: await cb.answer("Возврат не найден", show_alert=True); return
    txt = (f"↩️ ВОЗВРАТ #{rid} | тип: {'полный' if r['refund_type'] == 'full' else 'дубль'}\n"
           f"Платёж #{p['id']} | {p['amount_rub']} ₽ | статус: {r['status']}\n"
           f"Инициатор: {r['initiated_by']} | одобрил: {r['approved_by'] or '—'} | исполнил: {r['executed_by'] or '—'}")
    btns = []
    if r["status"] == "await_owner" and role_of(cb.from_user.id) == "owner":
        btns += [("✅ Одобрить", f"acc:appr:{rid}"), ("❌ Отклонить", f"acc:rej:{rid}")]
    if r["status"] == "approved":
        btns += [("✅ Возврат выполнен", f"acc:exec:{rid}")]
    btns.append(("🔙 Назад", "acc:refunds"))
    await cb.message.answer(txt, reply_markup=kb._kb(btns))
    await cb.answer()

# --- карточка из очереди (кнопки альбома 1..N) ---
@router.callback_query(F.data.startswith("user:nc:"))
async def nc_card(cb: CallbackQuery):
    nid = int(cb.data.split(":")[2])
    c = db.get_conn(); n = c.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone(); c.close()
    if not n: await cb.answer("Уведомление не найдено", show_alert=True); return
    kind = n["kind"] or "real"
    if kind == "suspicious":
        text = cards.deal_suspicious(n["name"], n["reg"], n["price"], round((1 - n["price"] / n["reg"]) * 100) if n["reg"] else 0,
                                     n["reg"], n["pct"], max(0.0, n["reg"] - n["price"]), "—", "—", n["stock"], n["addr"], n["plu"])
    elif kind == "hidden":
        text = cards.deal_hidden(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])
    elif kind == "restock":
        text = cards.restock(n["name"], n["price"], n["pct"], 0, n["stock"], n["addr"])
    else:
        text = cards.deal_real(n["name"], n["price"], n["reg"], n["pct"], n["stock"], n["addr"], n["plu"])
    mk = kb.card_kb(n["plu"], hidden=(kind == "hidden"), staff=(role_of(cb.from_user.id) in ("owner", "admin")))
    if n["img_url"]:
        from utils import media
        raw = await media.fetch_image(n["img_url"])
        if raw:
            await cb.message.answer_photo(BufferedInputFile(raw, filename="p.jpg"), caption=text, reply_markup=mk)
            await cb.answer(); return
    await cb.message.answer(text, reply_markup=mk)
    await cb.answer()

# --- Смена роли с кнопкой возврата ВНУТРИ меню роли ---
@router.callback_query(F.data.in_({"owner:switch", "admin:switch"}))
async def oswitch(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    await cb.message.edit_text("🔄 Сменить роль (возврат — кнопкой внизу меню роли):",
                               reply_markup=kb._kb([("🎧 Оператор поддержки", "owner:as:operator"),
                                                    ("🧪 Полевой тестировщик", "owner:as:tester")]))
    await cb.answer()

@router.callback_query(F.data.startswith("owner:as:"))
async def oas(cb: CallbackQuery):
    role = cb.data.split(":")[2]
    db.sset(f"actas:{cb.from_user.id}", role)
    await cb.message.edit_text(f"Вы в роли: {role}. Возврат — кнопка внизу.",
                               reply_markup=kb.main_menu(role, on_shift=True, back=True))
    await cb.answer()

@router.callback_query(F.data == "owner:back")
async def oback(cb: CallbackQuery):
    db.sset(f"actas:{cb.from_user.id}", "")
    await show_main(cb.bot, cb.from_user.id)
    await cb.answer()

# --- «Переделать текст»: корректный редактор со сбросом к дефолту ---
@router.callback_query(F.data == "txt:list")
async def xlist(cb: CallbackQuery):
    if role_of(cb.from_user.id) not in ("owner", "admin"): await cb.answer("Нет доступа", show_alert=True); return
    c = db.get_conn()
    if not c.execute("SELECT COUNT(*) c FROM bot_texts").fetchone()["c"]:
        c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES('announce_city',?,1)", (DEFAULTS["announce_city"],))
        c.commit()
    rs = c.execute("SELECT * FROM bot_texts ORDER BY id").fetchall(); c.close()
    await cb.message.edit_text("✏️ ШАБЛОНЫ ТЕКСТОВ БОТА:",
        reply_markup=kb._kb([(f"{r['template_key']}: {r['text'][:32]}", f"txt:edit:{r['id']}") for r in rs] +
                            [("➕ Добавить шаблон", "txt:new"), ("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data.startswith("txt:edit:"))
async def xedit(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2]); _T[cb.from_user.id] = tid
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (tid,)).fetchone(); c.close()
    await cb.message.edit_text(f"📝 {r['template_key']}\n\n{r['text']}\n\nПеременные: {{name}} {{price}} {{regular}} {{pct}} {{stock}} {{address}} {{plu}} {{date}} {{sum}} {{days}}",
        reply_markup=kb._kb([("✏️ Редактировать", f"txt:go:{tid}"), ("🔄 Сбросить к дефолту", f"txt:reset:{tid}"), ("🔙 Назад", "txt:list")]))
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
    tid = int(cb.data.split(":")[2])
    c = db.get_conn(); r = c.execute("SELECT * FROM bot_texts WHERE id=?", (tid,)).fetchone()
    default = DEFAULTS.get(r["template_key"])
    if default:
        c.execute("UPDATE bot_texts SET text=?, is_default=1 WHERE id=?", (default, tid))
    else:
        c.execute("UPDATE bot_texts SET is_default=1 WHERE id=?", (tid,))
    c.commit(); c.close()
    audit.log(cb.from_user.id, "text_reset", "bot_texts", tid)
    await cb.answer("🔄 Сброшено к дефолту" if default else "🔄 Помечен дефолтным (своего текста нет)", show_alert=True)
    await xlist(cb)

@router.callback_query(F.data == "txt:new")
async def xnew(cb: CallbackQuery, state: FSMContext):
    c = db.get_conn()
    cur = c.execute("INSERT INTO bot_texts (template_key,text,is_default) VALUES(?,?,0)", (f"custom_{db.now_ts()}", "Новый шаблон"))
    tid = cur.lastrowid; c.commit(); c.close()
    await state.set_state(fsm.TextEdit.value); await state.update_data(tid=tid)
    await cb.message.answer("Введите текст нового шаблона:"); await cb.answer()

# --- catch-all ---
@router_tail.callback_query()
async def unknown(cb: CallbackQuery):
    await cb.answer("Кнопка пока не подключена", show_alert=True)
