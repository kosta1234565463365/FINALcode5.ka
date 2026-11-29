# bot/handlers/fixes.py v1.0 — патч-раутер: правильные каталоги, мёртвые кнопки, карточки из очереди
from aiogram import Router, F
from aiogram.types import CallbackQuery, BufferedInputFile

from core import db
from core import config as cfg
from bot import keyboards as kb, cards
from bot.handlers.start import role_of
from bot.handlers import testing as TST
from bot.handlers import filters as fl

router = Router()      # подключается ПЕРВЫМ
router_tail = Router() # подключается ПОСЛЕДНИМ (catch-all)
CAT_NAMES = [c.split(" ", 1)[1] for c in kb.CATS]
OFF = "!"

def _cats_raw(u):
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    return [] if raw == [OFF] else raw

# --- каталоги: показываем ✅ корректно ---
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
    from datetime import datetime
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

# --- карточка из очереди уведомлений (кнопки альбома 1..N) ---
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

# --- catch-all: любая неподключённая кнопка даёт ответ, а не тишину ---
@router_tail.callback_query()
async def unknown(cb: CallbackQuery):
    await cb.answer("Кнопка пока не подключена", show_alert=True)
