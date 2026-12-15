# bot/handlers/store_deals.py v1.1 — раздел магазина: новые 🆕 + старые, фильтр категорий
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from core import db
from core import config as cfg

router = Router()
_SD = {}
PAGE = 10
NEW_WINDOW = 86400
NET_LABEL = {"pyaterochka": "🟣 Пятёрочка", "magnit": "🔴 Магнит", "dixy": "🟡 Дикси"}


def _cats(u):
    if not u:
        return list(cfg.DEFAULT_CATS)
    if (u["cats_on"] or "") == "!":
        return []
    return db.cats_on(u)


def _new_plus(uid, sid):
    c = db.get_conn()
    rows = c.execute("""SELECT DISTINCT plu FROM notifications
                        WHERE user_id=? AND store_id=? AND created_at>=?""",
                     (uid, sid, db.now_ts() - NEW_WINDOW)).fetchall()
    c.close()
    return {r["plu"] for r in rows}


def _rows(uid, sid):
    s = db.get_store(sid)
    addr = (s["address"] if s else "") or sid
    net = (s["network"] if s else "") or "pyaterochka"
    fresh = _new_plus(uid, sid)
    cats = _cats(db.get_user(uid))
    c = db.get_conn()
    rs = c.execute("""SELECT p.plu, p.regular, p.price, p.discount_pct, p.stock, p.promo_type,
                             pr.name, pr.category_name, pr.img_url
                      FROM prices p JOIN products pr ON pr.plu=p.plu
                      WHERE p.store_id=? AND p.regular>p.price AND p.price>0
                        AND (p.stock IS NULL OR p.stock>0)
                        AND COALESCE(p.stock_suspect,0)=0
                        AND p.ts=(SELECT MAX(ts) FROM prices x
                                  WHERE x.store_id=p.store_id AND x.plu=p.plu)
                      ORDER BY p.discount_pct DESC, p.price ASC LIMIT 600""", (sid,)).fetchall()
    c.close()
    out = []
    for r in rs:
        d = dict(r)
        if cats and d.get("category_name") and d["category_name"] not in cats:
            continue
        d["store_id"] = sid
        d["address"] = addr
        d["network"] = net
        d["is_new"] = d["plu"] in fresh
        out.append(d)
        if len(out) >= 200:
            break
    out.sort(key=lambda d: (0 if d["is_new"] else 1, -(d["discount_pct"] or 0)))
    return out, addr, net


def _markup(sid, n, page, pages, start):
    grid = []
    nums = [InlineKeyboardButton(text=str(i), callback_data=f"user:sdn:{sid}:{i}")
            for i in range(start, start + n + 1)]
    for i in range(0, len(nums), 5):
        grid.append(nums[i:i + 5])
    if pages > 1:
        grid.append([
            InlineKeyboardButton(text="⬅️", callback_data=f"user:sdp:{sid}:{max(0, page - 1)}"),
            InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=f"user:sd:{sid}"),
            InlineKeyboardButton(text="➡️", callback_data=f"user:sdp:{sid}:{min(pages - 1, page + 1)}"),
        ])
    grid.append([InlineKeyboardButton(text="🎚 Порог и каталоги", callback_data="user:seeker"),
                 InlineKeyboardButton(text="🔄 Обновить", callback_data=f"user:sd:{sid}")])
    grid.append([InlineKeyboardButton(text="🔙 Назад", callback_data="main:back")])
    return InlineKeyboardMarkup(inline_keyboard=grid)


async def _show(cb, sid, page=0):
    uid = cb.from_user.id
    rows, addr, net = _rows(uid, sid)
    _SD[uid] = {"sid": sid, "rows": rows}
    if not rows:
        await cb.message.edit_text(
            f"<b>{addr}</b>\n\nПодходящих скидок нет.\n"
            f"Включи больше каталогов или снизь порог.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎚 Порог и каталоги", callback_data="user:seeker")],
                [InlineKeyboardButton(text="🔄 Обновить", callback_data=f"user:sd:{sid}"),
                 InlineKeyboardButton(text="🔙 Назад", callback_data="main:back")]]))
        await cb.answer()
        return
    pages = max(1, (len(rows) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    start = page * PAGE
    part = rows[start:start + PAGE]
    nnew = sum(1 for r in rows if r["is_new"])
    head = (f"{NET_LABEL.get(net, '')} · <b>{addr}</b>\n"
            f"Скидок: <b>{len(rows)}</b> · 🆕 новых: <b>{nnew}</b> · "
            f"лучшая −{rows[0]['discount_pct']:.0f}%\n"
            f"<i>Новые сверху, остальные ниже.</i>\n" + "━" * 14 + "\n")
    body = "\n".join(
        f"{i}. {'🆕 ' if r['is_new'] else ''}<b>{r['name']}</b>\n"
        f"   {r['price']:.0f} ₽ вместо {r['regular']:.0f} ₽ (−{r['discount_pct']:.0f}%)"
        for i, r in enumerate(part, start + 1))
    await cb.message.edit_text(head + body,
                               reply_markup=_markup(sid, len(part), page, pages, start + 1))
    await cb.answer()


@router.callback_query(F.data.startswith("user:sd:"))
async def sd_open(cb: CallbackQuery):
    await _show(cb, cb.data.split(":", 2)[2], 0)


@router.callback_query(F.data.startswith("user:sdp:"))
async def sd_page(cb: CallbackQuery):
    p = cb.data.split(":")
    try:
        await _show(cb, p[2], int(p[3]))
    except Exception:
        await cb.answer()


@router.callback_query(F.data.startswith("user:sdn:"))
async def sd_card(cb: CallbackQuery):
    p = cb.data.split(":")
    st = _SD.get(cb.from_user.id) or {}
    rows = st.get("rows") or []
    try:
        n = int(p[3])
    except (IndexError, ValueError):
        await cb.answer()
        return
    if not (1 <= n <= len(rows)):
        await cb.answer("Позиция устарела — нажми 🔄 Обновить", show_alert=True)
        return
    from bot.handlers.user import _send_card
    await _send_card(cb, rows[n - 1])
    await cb.answer()
