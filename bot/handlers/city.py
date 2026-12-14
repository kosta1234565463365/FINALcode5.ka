# bot/handlers/city.py v1.0 — 4-й режим: скидки во всём городе, свои магазины не нужны
from aiogram import Router, F
from aiogram.types import CallbackQuery
from core import db
from core import config as cfg
from bot import keyboards as kb

router = Router()
_CITY = {}
PAGE = 10
NETS = (("all", "🌐 Все"), ("pyaterochka", "🟣 Пятёрочка"), ("magnit", "🔴 Магнит"))
NET_LABEL = {"pyaterochka": "🟣", "magnit": "🔴", "dixy": "🟡"}


def _cats(u):
    if (u["cats_on"] or "") == "!":
        return []
    return db.cats_on(u)


def _thr(u):
    return max(40, int(u["seeker_pct"] or u["threshold_pct"] or cfg.SEEKER_DEFAULT))


def _rows(uid, net):
    u = db.get_user(uid)
    if not u:
        return [], 0
    thr = _thr(u)
    cats = _cats(u)
    city = u["city"] or "Москва"
    c = db.get_conn()
    rs = c.execute("""SELECT p.store_id, p.plu, p.regular, p.price, p.discount_pct,
                             p.stock, p.promo_type, pr.name, pr.category_name, pr.img_url,
                             s.address, s.network
                      FROM prices p
                      JOIN products pr ON pr.plu=p.plu
                      JOIN stores s ON s.store_id=p.store_id
                      WHERE s.city=? AND s.status IN ('active','expected')
                        AND p.stock>0 AND p.regular>p.price AND p.discount_pct>=?
                        AND COALESCE(p.stock_suspect,0)=0
                        AND p.ts=(SELECT MAX(ts) FROM prices x
                                  WHERE x.store_id=p.store_id AND x.plu=p.plu)
                      ORDER BY p.discount_pct DESC, p.price ASC LIMIT 600""",
                   (city, thr)).fetchall()
    c.close()
    out = []
    for r in rs:
        d = dict(r)
        if net != "all" and (d.get("network") or "pyaterochka") != net:
            continue
        if cats and d.get("category_name") and d["category_name"] not in cats:
            continue
        out.append(d)
        if len(out) >= 200:
            break
    return out, thr


def _head(uid, rows, thr, net, page, pages):
    u = db.get_user(uid)
    city = (u["city"] if u else "") or "Москва"
    stores = len({r["store_id"] for r in rows})
    best = rows[0]["discount_pct"] if rows else 0
    x5 = sum(1 for r in rows if r.get("network") == "pyaterochka")
    mg = sum(1 for r in rows if r.get("network") == "magnit")
    return (f"🌆 СКИДКИ В ГОРОДЕ · {city}\n"
            f"Порог: <b>{thr}%</b> · найдено <b>{len(rows)}</b> в {stores} магазинах\n"
            f"🟣 Пятёрочка: {x5} · 🔴 Магнит: {mg} · лучшая −{best:.0f}%\n"
            f"Свои магазины выбирать не нужно — показываю весь город.\n"
            f"Стр. {page + 1} из {pages}\n"
            + "━" * 14 + "\n")


def _list_txt(rows, start):
    return "\n".join(
        f"{i}. {r['name']} — {r['price']:.0f} ₽ (−{r['discount_pct']:.0f}%)\n"
        f"{NET_LABEL.get(r.get('network'), '⚪')} {r['address']}"
        for i, r in enumerate(rows, start))


def _kb_main(uid, net, page, pages, rows):
    b = [(lbl, ("✅ " if k == net else "") + lbl and f"user:citynet:{k}") for k, lbl in NETS]
    b = [(f"{'✅ ' if k == net else ''}{lbl}", f"user:citynet:{k}") for k, lbl in NETS]
    nums = list(range(page * PAGE + 1, page * PAGE + len(rows) + 1))
    mk = kb.nums_kb(nums, page=page, pages=pages, prefix="user:cityn")
    extra = kb._kb(b + [("🎚 Изменить порог", "user:seeker"),
                        ("🔄 Обновить", "user:city"),
                        ("🔙 Назад", "main:back")], 3)
    return mk, extra


async def _show(cb, page=0, net=None):
    uid = cb.from_user.id
    st = _CITY.get(uid) or {"net": "all"}
    if net is not None:
        st["net"] = net
    rows, thr = _rows(uid, st["net"])
    st["rows"] = rows
    _CITY[uid] = st
    if not rows:
        await cb.message.edit_text(
            f"🌆 СКИДКИ В ГОРОДЕ\nПорог {thr}% — подходящих позиций сейчас нет.\n"
            f"Снизь порог до 40% или включи больше каталогов.",
            reply_markup=kb._kb([("🎚 Порог и каталоги", "user:seeker"),
                                 ("🔄 Обновить", "user:city"),
                                 ("🔙 Назад", "main:back")]))
        await cb.answer()
        return
    pages = max(1, (len(rows) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    st["page"] = page
    part = rows[page * PAGE:(page + 1) * PAGE]
    txt = _head(uid, rows, thr, st["net"], page, pages) + _list_txt(part, page * PAGE + 1)
    await cb.message.edit_text(txt, reply_markup=kb.nums_kb(
        list(range(page * PAGE + 1, page * PAGE + len(part) + 1)),
        page=page, pages=pages, prefix="user:cityn"))
    netbar = kb._kb([(f"{'✅ ' if k == st['net'] else ''}{lbl}", f"user:citynet:{k}")
                     for k, lbl in NETS] +
                    [("🎚 Порог", "user:seeker"), ("🔄 Обновить", "user:city"),
                     ("🔙 Назад", "main:back")], 3)
    await cb.message.answer("Фильтр сети и порог:", reply_markup=netbar)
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
        page = int(cb.data.split(":")[2])
    except ValueError:
        await cb.answer()
        return
    await _show(cb, page=page)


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
