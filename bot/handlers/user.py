# bot/handlers/user.py v4.0 CANON — Искатель / Радар / Актуальные / магазины / подписка / реферал / mute / ошибки / 🔄
import asyncio, time
from datetime import datetime
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, BufferedInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, tasks
from core import config as cfg
from core.notify import _classify
from bot import keyboards as kb, cards, fsm
from bot.handlers.start import _panel, show_main, _buy, role_of

router = Router()
CAT_NAMES = [c.split(" ", 1)[1] for c in kb.CATS]
OFF = "!"
_ACTUAL, _PICK, _BC, _REF_CD = {}, {}, {}, {}

def _hm(): return datetime.now(MSK := cfg.MSK).strftime("%H:%M")

def _cats_raw(u):
    raw = (u["cats_on"] or "").split(",") if u["cats_on"] else list(cfg.DEFAULT_CATS)
    return [] if raw == [OFF] else raw

# ---------- меню / навигация ----------
@router.callback_query(F.data == "main:back")
async def main_back(cb: CallbackQuery, state: FSMContext):
    await show_main(cb.bot, cb.from_user.id, state); await cb.answer()

@router.callback_query(F.data == "user:mute")
async def mute(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    val = 0 if (u["is_mute"] or u["is_muted"]) else 1
    db.set_user_field(cb.from_user.id, "is_mute", val); db.set_user_field(cb.from_user.id, "is_muted", val)
    await show_main(cb.bot, cb.from_user.id)
    await cb.answer("🔕 Уведомления остановлены" if val else "🔔 Уведомления возобновлены", show_alert=True)

# ---------- 🧭 Искатель ----------
@router.callback_query(F.data == "user:seeker")
async def seeker(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    pct = u["seeker_pct"] or u["threshold_pct"] or cfg.SEEKER_DEFAULT
    on = _cats_raw(u)
    await cb.message.edit_text(f"🧭 ИСКАТЕЛЬ СКИДОК\nПорог: <b>{pct}%</b> (приходят скидки от {pct}% до 100%)\n"
                               f"Каталогов включено: {len(on)} из 18\nЗавышенные скидки Пятёрочки приходят и разоблачаются.",
                               reply_markup=kb.seeker_kb(pct))
    await cb.answer()

@router.callback_query(F.data.startswith("user:sp:"))
async def seeker_set(cb: CallbackQuery, state: FSMContext):
    v = cb.data.split(":")[2]
    if v == "m":
        await state.set_state(fsm.Seeker.manual); await cb.message.edit_text("Введи порог скидки числом 1–99:"); await cb.answer(); return
    db.set_user_field(cb.from_user.id, "seeker_pct", int(v))
    await cb.answer(f"Порог Искателя: {v}%"); await seeker(cb)

@router.message(StateFilter(fsm.Seeker.manual))
async def seeker_manual(m: Message, state: FSMContext):
    await state.clear()
    try: n = max(1, min(99, int(m.text.strip())))
    except ValueError: await m.answer("Нужно число 1–99"); return
    db.set_user_field(m.from_user.id, "seeker_pct", n)
    await m.answer(f"Порог Искателя: {n}% ✅", reply_markup=kb.back())

@router.callback_query(F.data == "user:cats")
async def cats(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    await cb.message.edit_text("📂 Каталоги Искателя (тап — вкл/выкл):", reply_markup=kb.cats_kb(_cats_raw(u)))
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

# ---------- 🎯 Радар ----------
@router.callback_query(F.data == "user:radar")
async def radar(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id)
    items = db.list_radar(cb.from_user.id)
    sids = db.get_user_stores(cb.from_user.id)
    lines = [f"🎯 РАДАР (порог реагирования {u['radar_pct'] or cfg.RADAR_DEFAULT}%)"]
    if items and sids:
        c = db.get_conn()
        for it in items:
            rs = c.execute("""SELECT price FROM prices WHERE plu=? AND store_id IN (%s) ORDER BY ts DESC LIMIT 2"""
                           % ",".join("?" * len(sids)), (it["query"], *sids)).fetchall() if it["plu"] else []
            if not rs and it["plu"]:
                rs = c.execute("SELECT price FROM prices WHERE plu=? ORDER BY ts DESC LIMIT 2", (it["plu"],)).fetchall()
            if rs:
                drop = "" if len(rs) < 2 or rs[0]["price"] >= rs[1]["price"] else \
                       f" 🟢⬇ -{round((1 - rs[0]['price'] / rs[1]['price']) * 100)}%"
                lines.append(f"• {it['query']} — {rs[0]['price']:.0f} ₽{drop}")
            else:
                lines.append(f"• {it['query']} — жём данных")
        c.close()
    elif items:
        lines += [f"• {i['query']}" for i in items] + ["⚠️ Выбери магазины, чтобы получать цены."]
    else:
        lines.append("Пока пусто. Нажми «➕ Выбрать каталог».")
    all_on = bool(items) and all(i["enabled"] for i in items)
    await cb.message.edit_text("\n".join(lines), reply_markup=kb.radar_kb(items, all_on))
    await cb.answer()

@router.callback_query(F.data.startswith("user:rt:"))
async def radar_toggle(cb: CallbackQuery):
    items = {i["id"]: i for i in db.list_radar(cb.from_user.id)}
    rid = int(cb.data.split(":")[2])
    if rid in items: db.set_radar_enabled(cb.from_user.id, rid, 0 if items[rid]["enabled"] else 1)
    await cb.answer(); await radar(cb)

@router.callback_query(F.data == "user:rall")
async def radar_all(cb: CallbackQuery):
    items = db.list_radar(cb.from_user.id)
    db.radar_all_enabled(cb.from_user.id, 0 if all(i["enabled"] for i in items) else 1)
    await cb.answer(); await radar(cb)

@router.callback_query(F.data == "user:rp")
async def radar_pct(cb: CallbackQuery):
    await cb.message.edit_text("🎚 % реагирования Радара (по умолчанию 5):", reply_markup=kb.radar_pct_kb())
    await cb.answer()

@router.callback_query(F.data.startswith("user:rp:"))
async def radar_pct_set(cb: CallbackQuery, state: FSMContext):
    v = cb.data.split(":")[2]
    if v == "m":
        await state.set_state(fsm.Radar.manual); await cb.message.edit_text("Введи порог реагирования 1–100:"); await cb.answer(); return
    db.set_user_field(cb.from_user.id, "radar_pct", int(v)); await cb.answer(f"Порог Радара: {v}%"); await radar(cb)

@router.message(StateFilter(fsm.Radar.manual))
async def radar_manual(m: Message, state: FSMContext):
    await state.clear()
    try: n = max(1, min(100, int(m.text.strip())))
    except ValueError: await m.answer("Нужно число 1–100"); return
    db.set_user_field(m.from_user.id, "radar_pct", n); await m.answer(f"Порог Радара: {n}% ✅", reply_markup=kb.back())

@router.callback_query(F.data == "user:rcats")
async def radar_cats(cb: CallbackQuery):
    await cb.message.edit_text("Выбери каталог для слежки:",
                               reply_markup=kb._kb([(c, f"user:rcat:{i}") for i, c in enumerate(kb.CATS)] + [("🔙 Назад", "user:radar")]))
    await cb.answer()

@router.callback_query(F.data.startswith("user:rcat:"))
async def radar_cat(cb: CallbackQuery):
    name = CAT_NAMES[int(cb.data.split(":")[2])]
    c = db.get_conn()
    rows = c.execute("SELECT plu,name,img_url FROM products WHERE category_name=? AND img_url!='' ORDER BY last_seen_at DESC LIMIT 100",
                     (name,)).fetchall(); c.close()
    page = [dict(r) for r in rows[:cfg.RADAR_PAGE_MAX]]
    _PICK[cb.from_user.id] = page
    if not page:
        await cb.message.edit_text("В каталоге пока нет товаров с фото.", reply_markup=kb.back("user:rcats")); await cb.answer(); return
    media = await _album(cb, page)
    if media: await cb.message.answer_media_group(media)
    txt = "Выберите товар для слежки, любые изменения цены будут вам присылаться автоматически:\n" + \
          "\n".join(f"{i}. {p['name']}" for i, p in enumerate(page, 1))
    await cb.message.answer(txt, reply_markup=kb.nums_kb(list(range(1, len(page) + 1)), prefix="user:rpick"))
    await cb.answer()

async def _album(cb, page):
    from utils import media
    return await media.build_album([{"img": p["img_url"]} for p in page])

@router.callback_query(F.data.startswith("user:rpick:"))
async def radar_pick(cb: CallbackQuery):
    page = _PICK.get(cb.from_user.id) or []
    n = int(cb.data.split(":")[2])
    if 1 <= n <= len(page):
        p = page[n - 1]
        db.add_radar(cb.from_user.id, p["name"].lower())
        c = db.get_conn(); c.execute("UPDATE radar SET plu=? WHERE user_id=? AND query=?", (p["plu"], cb.from_user.id, p["name"].lower())); c.commit(); c.close()
        await cb.answer("✅ Товар выбран, слежка включена", show_alert=True)
    else:
        await cb.answer()
    await radar(cb)

# ---------- 🔥 Актуальные ----------
def _actual_rows(uid):
    u = db.get_user(uid); thr = u["seeker_pct"] or u["threshold_pct"] or cfg.SEEKER_DEFAULT
    cats = _cats_raw(u)
    sids = db.get_user_stores(uid)
    if not sids or cats == [] and u["cats_on"] == OFF: return []
    c = db.get_conn()
    rs = c.execute("""SELECT p.plu, pr.name, pr.category_name, pr.img_url, p.regular, p.price, p.discount_pct,
            p.stock, p.promo_type, s.address, s.store_id
        FROM prices p JOIN products pr ON pr.plu=p.plu JOIN stores s ON s.store_id=p.store_id
        WHERE p.store_id IN (%s) AND p.stock>0 AND p.regular>p.price AND p.discount_pct>=?
          AND p.ts=(SELECT MAX(ts) FROM prices x WHERE x.store_id=p.store_id AND x.plu=p.plu)
        ORDER BY p.discount_pct DESC LIMIT 100""" % ",".join("?" * len(sids)), (*sids, thr)).fetchall()
    c.close()
    return [dict(r) for r in rs if not cats or r["category_name"] in cats]

@router.callback_query(F.data == "user:actual")
async def actual(cb: CallbackQuery):
    rows = _actual_rows(cb.from_user.id)
    _ACTUAL[cb.from_user.id] = rows
    if not rows:
        await cb.message.edit_text("🔥 Актуальных скидок по твоим магазинам сейчас нет.", reply_markup=kb.back())
        await cb.answer(); return
    page = rows[:10]
    txt = "🔥 АКТУАЛЬНЫЕ СКИДКИ ПРЯМО СЕЙЧАС:\n" + "\n".join(
        f"{i}. {r['name']} — {r['price']:.0f} ₽ (-{r['discount_pct']:.0f}%)\n   {r['address']}" for i, r in enumerate(page, 1))
    await cb.message.edit_text(txt, reply_markup=kb.nums_kb(list(range(1, len(page) + 1)),
                           pages=(len(rows) + 9) // 10, page=0, prefix="user:an"))
    await cb.answer()

@router.callback_query(F.data.startswith("user:an:"))
async def actual_nav(cb: CallbackQuery):
    rows = _ACTUAL.get(cb.from_user.id) or []
    part = cb.data.split(":")
    if part[2] == "p":
        k = int(part[3]); page = rows[k * 10:(k + 1) * 10]
        txt = "🔥 АКТУАЛЬНЫЕ СКИДКИ (стр. %d):\n" % (k + 1) + "\n".join(
            f"{i}. {r['name']} — {r['price']:.0f} ₽ (-{r['discount_pct']:.0f}%)\n   {r['address']}" for i, r in enumerate(page, k * 10 + 1))
        await cb.message.edit_text(txt, reply_markup=kb.nums_kb(list(range(k * 10 + 1, k * 10 + len(page) + 1)),
                               pages=(len(rows) + 9) // 10, page=k, prefix="user:an"))
        await cb.answer(); return
    n = int(part[2])
    if 1 <= n <= len(rows): await _send_card(cb, rows[n - 1])
    await cb.answer()

def _stable_window(sid, plu):
    c = db.get_conn()
    r = c.execute("SELECT MIN(ts) a, MAX(ts) b FROM prices WHERE store_id=? AND plu=? AND regular>0 AND abs(price-regular)<0.01",
                  (sid, plu)).fetchone(); c.close()
    f = datetime.fromtimestamp(r["a"], cfg.MSK).strftime("%d.%m.%y") if r and r["a"] else "—"
    t = datetime.fromtimestamp(r["b"], cfg.MSK).strftime("%d.%m.%y") if r and r["b"] else "—"
    return f, t

async def _send_card(cb, r):
    b = db.get_baseline(r["store_id"], r["plu"])
    base = b["baseline_price"] if b else r["regular"]
    kind, tag, pct, base_used = _classify(r["regular"], r["price"], base, r["promo_type"] or "")
    claimed = round((1 - r["price"] / r["regular"]) * 100) if r["regular"] else 0
    if kind == "suspicious":
        w = _stable_window(r["store_id"], r["plu"])
        text = cards.deal_suspicious(r["name"], r["regular"], r["price"], claimed, base_used, pct,
                                     max(0.0, base_used - r["price"]), w[0], w[1], r["stock"], r["address"], r["plu"])
    elif kind == "hidden":
        text = cards.deal_hidden(r["name"], r["price"], base_used, pct, r["stock"], r["address"], r["plu"])
    else:
        text = cards.deal_real(r["name"], r["price"], r["regular"], pct, r["stock"], r["address"], r["plu"])
    kb_ = kb.card_kb(r["plu"], hidden=(kind == "hidden"), staff=(role_of(cb.from_user.id) in ("owner", "admin")))
    if r["img_url"]:
        from utils import media
        raw = await media.fetch_image(r["img_url"])
        if raw: await cb.message.answer_photo(BufferedInputFile(raw, filename="p.jpg"), caption=text, reply_markup=kb_); return
    await cb.message.answer(text, reply_markup=kb_)

# ---------- 🟨 штрихкод / 🔄 / ошибка ----------
@router.callback_query(F.data.startswith("user:bc:"))
async def barcode(cb: CallbackQuery):
    plu = cb.data.split(":")[2]; key = (cb.from_user.id, plu)
    if _BC.get(key):
        try: await cb.bot.delete_message(cb.from_user.id, _BC[key])
        except Exception: pass
        _BC.pop(key, None); await cb.answer("Свёрнуто"); return
    from utils.barcode import code128_png
    try: buf = code128_png(plu)
    except ValueError: await cb.answer("Некорректный PLU", show_alert=True); return
    m = await cb.bot.send_photo(cb.from_user.id, BufferedInputFile(buf.getvalue(), filename="bc.png"),
                                caption=f"🟨 Штрихкод товара (PLU {plu})")
    _BC[key] = m.message_id; await cb.answer()

@router.callback_query(F.data.startswith("user:refresh:"))
async def refresh(cb: CallbackQuery):
    uid = cb.from_user.id
    if not (cfg.REFRESH_FROM <= _hm() <= cfg.REFRESH_TO):
        await cb.answer("🔄 работает с 08:00 до 21:40", show_alert=True); return
    if time.monotonic() - _REF_CD.get(uid, 0) < cfg.REFRESH_COOLDOWN_S:
        await cb.answer("Не чаще 1 раза в 20 секунд", show_alert=True); return
    _REF_CD[uid] = time.monotonic()
    plu = cb.data.split(":")[2]; sids = db.get_user_stores(uid)
    if not sids: await cb.answer("Сначала выбери магазины", show_alert=True); return
    c = db.get_conn()
    rs = c.execute("""SELECT s.address, p.price, p.stock, p.ts FROM prices p JOIN stores s ON s.store_id=p.store_id
        WHERE p.plu=? AND p.store_id IN (%s) AND p.ts=(SELECT MAX(ts) FROM prices x WHERE x.store_id=p.store_id AND x.plu=p.plu)"""
                   % ",".join("?" * len(sids)), (plu, *sids)).fetchall(); c.close()
    fresh = max([r["ts"] for r in rs], default=0) > db.now_ts() - cfg.FRESH_MIN * 60
    if fresh:
        age = max(1, (db.now_ts() - max(r["ts"] for r in rs)) // 60)
        await cb.message.answer(_refresh_text(plu, rs, f"обновлено {age} мин. назад"))
        await cb.answer(); return
    tasks.enqueue("refresh", {"store_id": sids[0], "plus": [plu]}, priority=tasks.P_REFRESH)
    m = await cb.message.answer("⏳ Получаем данные из магазина… осталось: ~15 сек")
    asyncio.create_task(_wait_refresh(cb.bot, uid, plu, sids, m.message_id))
    await cb.answer()

def _refresh_text(plu, rs, note=""):
    live = [r for r in rs if r["stock"] > 0]
    if live:
        return (f"✅ Скидка ещё действует в {len(live)} магазинах ({note}):\n" +
                "\n".join(f"• {r['address']} ({r['stock']:.0f} шт.) — {r['price']:.0f} ₽" for r in live))
    cur = rs[0]["price"] if rs else 0
    return f"❌ Вчерашняя акция закончилась (текущая цена: {cur:.0f} ₽) {note}"

async def _wait_refresh(bot, uid, plu, sids, msg_id):
    start = db.now_ts()
    for _ in range(12):
        await asyncio.sleep(5)
        c = db.get_conn()
        rs = c.execute("""SELECT s.address, p.price, p.stock, p.ts FROM prices p JOIN stores s ON s.store_id=p.store_id
            WHERE p.plu=? AND p.store_id IN (%s) AND p.ts>?""" % ",".join("?" * len(sids)), (plu, *sids, start)).fetchall()
        c.close()
        if rs:
            try: await bot.edit_message_text(_refresh_text(plu, [dict(r) for r in rs]), chat_id=uid, message_id=msg_id)
            except Exception: pass
            return
    try: await bot.edit_message_text("❌ Не удалось получить свежие данные, попробуй позже.", chat_id=uid, message_id=msg_id)
    except Exception: pass

@router.callback_query(F.data.startswith("user:err:"))
async def err_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.ErrorReport.text)
    await state.update_data(plu=cb.data.split(":")[2])
    await cb.message.answer("⚠️ Опиши, что не так (до 1000 символов). Отчёт уйдёт Владельцу и Админу:")
    await cb.answer()

@router.message(StateFilter(fsm.ErrorReport.text))
async def err_text(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    txt = (m.text or "")[:cfg.TEXT_MAX]
    plu = data.get("plu", "")
    sid, name = "", ""
    if plu:
        r = db.last_price(db.get_user_stores(m.from_user.id)[0], plu) if db.get_user_stores(m.from_user.id) else None
        if r: sid, name = r["store_id"], ""
        c = db.get_conn(); pr = c.execute("SELECT name FROM products WHERE plu=?", (plu,)).fetchone(); c.close()
        name = pr["name"] if pr else ""
    eid = db.create_user_error(m.from_user.id, sid, plu, name, txt, "user")
    await m.answer("✅ Отчёт об ошибке отправлен Владельцу и Админу." if eid else "Лимит на сегодня: 10 ошибок. Попробуй завтра.",
                   reply_markup=kb.back())

# ---------- 🏪 магазины ----------
@router.callback_query(F.data == "user:stores")
async def stores(cb: CallbackQuery):
    ids = db.get_user_stores(cb.from_user.id)
    rows = db.store_addresses(ids)
    txt = "🏪 ТВОИ МАГАЗИНЫ:\n" + ("\n".join(f"• {r['address']} [{r['status']}]" for r in rows) if rows else "Пока нет ни одного.")
    txt += "\n\nМенять набор можно 1 раз в 24 часа."
    await cb.message.edit_text(txt, reply_markup=kb.stores_user_kb()); await cb.answer()

@router.callback_query(F.data == "user:st:add")
async def st_add(cb: CallbackQuery):
    uid = cb.from_user.id
    if not db.stores_change_allowed(uid):
        u = db.get_user(uid)
        nxt = datetime.fromtimestamp(u["last_stores_change"] + 86400, cfg.MSK).strftime("%d.%m %H:%M")
        await cb.answer(f"Магазины меняются 1 раз в 24 ч. Следующее изменение: {nxt}", show_alert=True); return
    u = db.get_user(uid)
    rows = db.stores_in_city(u["city"] or "Москва", 10)
    if not rows: await cb.answer("В твоём городе пока нет магазинов", show_alert=True); return
    await cb.message.edit_text("Выбери магазин:", reply_markup=kb._kb(
        [(f"➕ {r['address']}", f"user:stadd:{r['store_id']}") for r in rows] + [("🔙 Назад", "user:stores")]))
    await cb.answer()

@router.callback_query(F.data.startswith("user:stadd:"))
async def st_added(cb: CallbackQuery):
    db.set_user_store(cb.from_user.id, cb.data.split(":")[2]); db.mark_stores_change(cb.from_user.id)
    await cb.answer("Магазин добавлен ✅", show_alert=True); await stores(cb)

@router.callback_query(F.data == "user:st:del")
async def st_del(cb: CallbackQuery):
    rows = db.store_addresses(db.get_user_stores(cb.from_user.id))
    if not rows: await cb.answer("Список пуст", show_alert=True); return
    await cb.message.edit_text("Какой магазин убрать?", reply_markup=kb._kb(
        [(f"➖ {r['address']}", f"user:stdel:{r['store_id']}") for r in rows] + [("🔙 Назад", "user:stores")]))
    await cb.answer()

@router.callback_query(F.data.startswith("user:stdel:"))
async st_deleted = None  # placeholder removed

@router.callback_query(F.data.startswith("user:stdel:"))
async def st_deleted(cb: CallbackQuery):
    db.del_user_store(cb.from_user.id, cb.data.split(":")[2]); db.mark_stores_change(cb.from_user.id)
    await cb.answer("Магазин убран ❌", show_alert=True); await stores(cb)

# ---------- 💎 подписка / 🎁 реферал ----------
@router.callback_query(F.data == "user:subs")
async def subs(cb: CallbackQuery):
    u = db.get_user(cb.from_user.id); now = db.now_ts()
    if (u["active_until"] or 0) > now and u["tariff_id"]:
        c = db.get_conn(); t = c.execute("SELECT name FROM tariffs WHERE id=?", (u["tariff_id"],)).fetchone(); c.close()
        days = (u["active_until"] - now) // 86400
        txt = cards.subscription_card(t["name"] if t else "—", u["active_until"], days)
    else:
        txt = "💎 МОЯ ПОДПИСКА\n📅 Статус: 🔴 не активна.\nВыбери тариф, чтобы включить скидки."
    await cb.message.edit_text(txt, reply_markup=kb._kb([("💳 Продлить подписку", "user:renew"), ("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data == "user:renew")
async def renew(cb: CallbackQuery):
    c = db.get_conn(); rows = c.execute("SELECT * FROM tariffs WHERE is_active=1 ORDER BY price_rub").fetchall(); c.close()
    await cb.message.edit_text("💳 Выберите тариф:", reply_markup=kb._kb(
        [(f"{r['name']} — {r['price_rub']}₽ / {r['duration_days']} дн.", f"user:buy:{r['id']}") for r in rows] + [("🔙 Назад", "user:subs")]))
    await cb.answer()

@router.callback_query(F.data.startswith("user:buy:"))
async def buy(cb: CallbackQuery):
    from bot.handlers.start import _buy as buy_fn
    await buy_fn(cb.bot, cb.from_user.id, int(cb.data.split(":")[2])); await cb.answer()

@router.callback_query(F.data == "user:ref")
async def ref(cb: CallbackQuery):
    uid = cb.from_user.id
    c = db.get_conn()
    clicks = c.execute("SELECT COUNT(*) c FROM referrals WHERE referrer_id=?", (uid,)).fetchone()["c"]
    paid = c.execute("""SELECT COUNT(*) c FROM referrals r JOIN users u ON u.user_id=r.referred_id
        WHERE r.referrer_id=? AND u.active_until>?""", (uid, db.now_ts())).fetchone()["c"]
    bonus = c.execute("SELECT COALESCE(SUM(bonus_rub),0) s FROM referrals WHERE referrer_id=? AND bonus_granted_at IS NOT NULL", (uid,)).fetchone()["s"]
    c.close()
    await cb.message.edit_text(cards.referral_card(f"https://t.me/{(await cb.bot.get_me()).username}?start=ref_{uid}", clicks, paid, bonus),
                               reply_markup=kb._kb([("📤 Переслать приглашение другу", "user:refsend"), ("🔙 Назад", "main:back")]))
    await cb.answer()

@router.callback_query(F.data == "user:refsend")
async def refsend(cb: CallbackQuery):
    uid = cb.from_user.id
    await cb.message.answer(f"👇 Перешли это сообщение другу:\n\nЛови доступ к закрытому боту со скидками 50–80% в Пятёрочке, "
                            f"Магните и Дикси у нашего дома — по моей ссылке скидка 20% на первый месяц!\n"
                            f"https://t.me/{(await cb.bot.get_me()).username}?start=ref_{uid}")
    await cb.answer()

# ---------- 🆘 поддержка ----------
@router.callback_query(F.data == "user:help")
async def help_start(cb: CallbackQuery, state: FSMContext):
    tid = db.create_ticket(cb.from_user.id)
    if not tid:
        await cb.answer("Лимит: 5 обращений в день. Попробуй завтра.", show_alert=True); return
    await state.set_state(fsm.Support.text); await state.update_data(tid=tid)
    await cb.message.answer(f"🆘 Тикет #{tid} создан. Опиши проблему — оператор на смене ответит сюда.")
    await cb.answer()

@router.message(StateFilter(fsm.Support.text))
async def support_text(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    db.add_ticket_msg(data["tid"], "user", m.from_user.id, (m.text or "")[:cfg.TEXT_MAX])
    await m.answer("👤 Сообщение добавлено в тикет. Оператор ответит скоро.", reply_markup=kb.back())

@router.message(F.text)
async def fallback(m: Message, state: FSMContext):
    if await state.get_state(): return
    c = db.get_conn()
    r = c.execute("SELECT id FROM tickets WHERE user_id=? AND status='open' ORDER BY id DESC LIMIT 1", (m.from_user.id,)).fetchone()
    c.close()
    if r:
        db.add_ticket_msg(r["id"], "user", m.from_user.id, (m.text or "")[:cfg.TEXT_MAX])
        await m.answer(f"👤 Сообщение добавлено в тикет #{r['id']}.")
