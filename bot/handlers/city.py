# bot/handlers/city.py v1.2 — 4-й режим: фильтр сети в SQL, alarm допущен, квота на сеть
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from core import db
from core import config as cfg

router = Router()
_CITY = {}
PAGE = 10
NETS = (("all", "🌐 Все"), ("pyaterochka", "🟣 Пятёрочка"), ("magnit", "🔴 Магнит"))
NET_LABEL = {"pyaterochka": "🟣", "magnit": "🔴", "dixy": "🟡"}


def _cats(u):
    if not u:
        return list(cfg.DEFAULT_CATS)
    if (u["cats_on"] or "") == "!":
        return []
    return db.cats_on(u)


def _thr(u):
    if not u:
        return 40
    return max(40, int(u["seeker_pct"] or u["threshold_pct"] or cfg.SEEKER_DEFAULT))


def _query(city, thr, net, limit):
    sql = """SELECT p.store_id, p.plu, p.regular, p.price, p.discount_pct,
                    p.stock, p.promo_type, pr.name, pr.category_name, pr.img_url,
                    s.address, s.network
             FROM prices p
             JOIN products pr ON pr.plu=p.plu
             JOIN stores s ON s.store_id=p.store_id
             WHERE s.city=? AND s.status IN ('active','expected','alarm')
               AND p.stock>0 AND p.regular>p.price AND p.discount_pct>=?
               AND COALESCE(p.stock_suspect,0)=0
               AND p.ts=(SELECT MAX(ts) FROM prices x
                         WHERE x.store_id=p.store_id AND x.plu=p.plu)"""
    args = [city, thr]
    if net != "all":
        sql += " AND COALESCE(NULLIF(s.network,''),'pyaterochka')=?"
        args.append(net)
    sql += " ORDER BY p.discount_pct DESC, p.price ASC LIMIT ?"
    args.append(limit)
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(sql, args)]
    c.close()
    return rows


def _rows(uid, net):
    u = db.get_user(uid)
    thr = _thr(u)
    cats = _cats(u)
    city = (u["city"] if u else "") or "Москва"
    raw = _query(city, thr, net, 1200)
    out = []
    for d in raw:
        if cats and d.get("category_name") and d["category_name"] not in cats:
            continue
        out.append(d)
        if len(out) >= 300:
            break
    return out, thr


def _markup(n, page, pages, net, start):
    grid = []
    nums = [InlineKeyboardButton(text=str(i), callback_data=f"user:cityn:{i}")
            for i in range(start, start + n + 1)]
    for i in range(0, len(nums), 5):
        grid.append(nums[i:i + 5])
    if pages > 1:
        grid.append([
            InlineKeyboardButton(text="⬅️", callback_data=f"user:cityn:p:{max(0, page - 1)}"),
            InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="user:city"),
            InlineKeyboardButton(text="➡️", callback_data=f"user:cityn:p:{min(pages - 1, page + 1)}"),
        ])
    grid.append([InlineKeyboardButton(text=("✅ " if k == net else "") + lbl,
                                      callback_data=f"user:citynet:{k}") for k, lbl in NETS])
    grid.append([InlineKeyboardButton(text="🎚 Порог", callback_data="user:seeker"),
                 InlineKeyboardButton(text="🔄 Обновить", callback_data="user:city"),
                 InlineKeyboardButton(text="🔙 Назад", callback_data="main:back")])
    return InlineKeyboardMarkup(inline_keyboard=grid)


def _empty_markup():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎚 Порог и каталоги", callback_data="user:seeker")],
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="user:city"),
         InlineKeyboardButton(text="🔙 Назад", callback_data="main:back")]])


async def _show(cb, page=0, net=None):
    uid = cb.from_user.id
    st = _CITY.get(uid) or {"net": "all"}
    if net is not None:
        st["net"] = net
    rows, thr = _rows(uid, st["net"])
    st["rows"] = rows
    _CITY[uid] = st
    u = db.get_user(uid)
    city = (u["city"] if u else "") or "Москва"
    if not rows:
        await cb.message.edit_text(
            f"🌆 <b>СКИДКИ В ГОРОДЕ · {city}</b>\n\n"
            f"Порог <b>{thr}%</b> — подходящих позиций сейчас нет.\n"
            f"Снизь порог до 40% или включи больше каталогов.",
            reply_markup=_empty_markup())
        await cb.answer()
        return
    pages = max(1, (len(rows) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    st["page"] = page
    start = page * PAGE
    part = rows[start:start + PAGE]
    stores = len({r["store_id"] for r in rows})
    x5 = sum(1 for r in rows if r.get("network") == "pyaterochka")
    mg = sum(1 for r in rows if r.get("network") == "magnit")
    head = (f"🌆 <b>СКИДКИ В ГОРОДЕ · {city}</b>\n"
            f"Порог <b>{thr}%</b> · найдено <b>{len(rows)}</b> в {stores} магазинах\n"
            f"🟣 {x5} · 🔴 {mg} · лучшая −{rows[0]['discount_pct']:.0f}%\n"
            f"<i>Свои магазины не нужны — показываю весь город.</i>\n"
            + "━" * 14 + "\n")
    body = "\n".join(
        f"{i}. <b>{r['name']}</b> — {r['price']:.0f} ₽ (−{r['discount_pct']:.0f}%)\n"
        f"{NET_LABEL.get(r.get('network'), '⚪')} {r['address']}"
        for i, r in enumerate(part, start + 1))
    await cb.message.edit_text(head + body,
                               reply_markup=_markup(len(part), page, pages, st["net"], start + 1))
    await cb.answer()


@router.callback_query(F.data == "user:city")
async def city_main(cb: CallbackQuery):
    await _show(cb, page=0)


@router.callback_query(F.data.startswith("user:citynet:"))
async def city_net(cb: CallbackQuery):
    net = cb.data.split(":")[2]
    if net not in dict(NETS):
        await cb.answer("Неизвестная сеть")
        return
    await _show(cb, page=0, net=net)


@router.callback_query(F.data.startswith("user:cityp:"))
async def city_page(cb: CallbackQuery):
    try:
        await _show(cb, page=int(cb.data.split(":")[2]))
    except Exception:
        await cb.answer()


@router.callback_query(F.data.startswith("user:cityn:"))
async def city_card(cb: CallbackQuery):
    part = cb.data.split(":")
    if len(part) > 3 and part[2] == "p":
        try:
            await _show(cb, page=int(part[3]))
        except Exception:
            await cb.answer()
        return
    st = _CITY.get(cb.from_user.id) or {}
    rows = st.get("rows") or []
    try:
        n = int(part[2])
    except ValueError:
        await cb.answer()
        return
    if not (1 <= n <= len(rows)):
        await cb.answer("Позиция устарела — нажми 🔄 Обновить", show_alert=True)
        return
    from bot.handlers.user import _send_card
    await _send_card(cb, rows[n - 1])
    await cb.answer()
