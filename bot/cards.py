# bot/cards.py v1.0 CANON — все шаблоны сообщений дословно (§6)
import html
from datetime import datetime, timezone, timedelta
from core.config import MSK

def esc(s) -> str: return html.escape(str(s or ""))

STATUS_EMOJI = {"active": "🟢", "expected": "🟡", "normal": "✅", "paused": "🟠",
                "alarm": "⏰", "broken": "💥", "deleted": "⚫"}
STATUS_LABEL = {"active": "Активный", "expected": "Ожидающий", "normal": "Обычный",
                "paused": "На паузе", "alarm": "Будильник", "broken": "Сломанный", "deleted": "Удалённый"}

def _stock_line(stock, full=False):
    warn = " ⚠️ (Мало!)" if stock <= 2 else ""
    label = "Остаток в магазине" if full else "Остаток"
    return f"📦 {label}: {stock:.0f} шт.{warn}"

def deal_real(name, price, regular, pct, stock, addr, plu):
    return (f"🔥 СКИДКА -{pct:.0f}%\n🛍 {esc(name)}\n💸 Цена сейчас: {price:.0f} ₽\n"
            f"🏷 Обычная цена: {regular:.0f} ₽ (-{pct:.0f}%)\n{_stock_line(stock, True)}\n"
            f"🏪 Магазин: {esc(addr)}\n🔢 Артикул (PLU): {esc(plu)}")

def deal_suspicious(name, claimed_old, price, claimed_pct, base, real_pct, saving,
                    stable_from, stable_to, stock, addr, plu):
    return (f"⚠️ ПОДОЗРИТЕЛЬНАЯ СКИДКА (Искусственная наценка!)\n🛍 {esc(name)}\n"
            f"🏷 Магазин пишет: было {claimed_old:.0f}₽ → стало {price:.0f}₽ (-{claimed_pct:.0f}%) — НЕДЕЙСТВИТЕЛЬНО!\n"
            f"📉 На самом деле: цену завысили прямо перед скидкой!\n"
            f"Стандартная цена, которая держалась долго: {base:.0f}₽\n"
            f"• Реальная скидка всего -{real_pct:.0f}% (экономия {saving:.0f} ₽)\n"
            f"• с {stable_from} по {stable_to} товар продавался по {base:.0f} ₽\n"
            f"{_stock_line(stock)}\n🏪 Магазин: {esc(addr)}\n🔢 Артикул (PLU): {esc(plu)}")

def deal_hidden(name, price, base, pct, stock, addr, plu):
    return (f"⚡️ СКРЫТЫЙ ОБВАЛ (-{pct:.0f}%)\n"
            f"произошло снижение цены, но магазин не объявил — тайная или будущая скидка, успей забрать!\n"
            f"🛍 {esc(name)}\n💸 Цена сейчас: {price:.0f} ₽\n🏷 Обычная цена: {base:.0f} ₽ (-{pct:.0f}%)\n"
            f"{_stock_line(stock, True)}\n🏪 Магазин: {esc(addr)}\n🔢 Артикул (PLU): {esc(plu)}\n"
            f"P.S. Актуальность обвала — кнопка «🔄 Проверить актуальность» ниже.")

def deal_radar(name, price, old, pct, stock, addr, plu):
    return (f"🎯 РАДАР (-{pct:.0f}%)\n🛍 {esc(name)}\n💸 Цена сейчас: {price:.0f} ₽ — было {old:.0f} ₽\n"
            f"{_stock_line(stock)}\n🏪 Магазин: {esc(addr)}\n🔢 Артикул (PLU): {esc(plu)}")

def price_lower(name, old_price, new_price, addr, store_id, quote=None):
    head = f"↩️ Ответ на: «{esc(quote)}»\n" if quote else ""
    return (f"{head}📦 ЦЕНА СТАЛА ЕЩЕ НИЖЕ! {old_price:.0f}₽ → {new_price:.0f}₽\n🛍 {esc(name)}\n"
            f"📈 была по скидке {old_price:.0f}₽, стала {new_price:.0f}₽!\n🏪 [{esc(store_id)}] {esc(addr)}")

def restock(name, price, pct, old_stock, new_stock, addr, quote=None):
    head = f"↩️ Ответ на: «{esc(quote)}»\n" if quote else ""
    return (f"{head}📦 ПОПОЛНЕНИЕ ОСТАТКА!\n🛍 {esc(name)}\n✅ Акция всё ещё действует: {price:.0f} ₽ (-{pct:.0f}%)\n"
            f"📈 Остаток вырос: было {old_stock:.0f} → стало {new_stock:.0f}\n🏪 {esc(addr)}")

def morning7_header():
    return "🌅 Акции которые сегодня будут в магазине:\n*точная информация придёт вам в 8:00"

def morning8_summary(new_items, cont_items):
    lines = ["🕗 МАГАЗИНЫ ОТКРЫТЫ • АКЦИИ НА СЕГОДНЯ (08:00)",
             "Все цены и остатки перепроверены к открытию зала:", "🔥 Новые (ввели сегодня утром):"]
    lines += [f"• {esc(n)} — {p:.0f} ₽ (-{pc:.0f}%) | {esc(a)} (остаток: {s:.0f} шт.)" for n, p, pc, a, s in new_items] or ["• нет"]
    lines.append("♻️ Продолжают действовать со вчерашнего дня:")
    lines += [f"{i}. {esc(n)} — {p:.0f} ₽ (-{pc:.0f}%) | {esc(a)} (остаток: {s:.0f} шт.)"
              for i, (n, p, pc, a, s) in enumerate(cont_items, 1)] or ["• нет"]
    return "\n".join(lines)

def album_list(groups):
    lines = []
    for addr, items in groups:
        lines.append(f"{esc(addr)} | {len(items)} шт:")
        lines += [f"{num}. {esc(n)} — {p:.0f} ₽ (-{pc:.0f}%)" for num, n, p, pc in items]
    lines.append("Чтобы посмотреть ПОДРОБНЕЕ — нажмите номер снизу:")
    return "\n".join(lines)

def store_card(s, maps_link=""):
    st = s["status"]
    seen = datetime.fromtimestamp(s["last_seen_at"] or s["created_at"], MSK).strftime("%H:%M %d.%m.%Y")
    extra = f"\nДо паузы: {STATUS_EMOJI.get(s['pause_prev'], '')} {STATUS_LABEL.get(s['pause_prev'], '')}" if st == "paused" and s["pause_prev"] else ""
    link = f" ({maps_link})" if maps_link else ""
    return (f"🏪 Магазин\nГород: {esc(s['city'])}\nАдрес: {esc(s['address'])}{link}\nКод: {esc(s['store_id'])}\n"
            f"Статус: {STATUS_EMOJI.get(st, '⚪')} {STATUS_LABEL.get(st, st)}\nБыл в сети: {seen}{extra}")

def history_line(f, t, actor):
    return (f"{STATUS_EMOJI.get(f, '⚪')} {STATUS_LABEL.get(f, f)} → {STATUS_EMOJI.get(t, '⚪')} {STATUS_LABEL.get(t, t)}\n"
            f"Перевёл: {esc(actor)}")

def tester_card(name, stock, reg, price, need_x5, promo, plu):
    return (f"<b>Название:</b> {esc(name)}\n<b>Остаток:</b> {stock:.0f}\n<b>Цена без скидки:</b> {reg:.0f} ₽\n"
            f"<b>Цена со скидкой:</b> {price:.0f} ₽\n<b>Нужна карта Х5:</b> {esc(need_x5)}\n"
            f"<b>Акция:</b> {esc(promo)}\n<b>Артикул:</b> {esc(plu)}\n\n"
            f"проверь цену на бумажном ценнике, на ТСД, остаток, и нужна ли карта х5. если есть какая нибудь акция 1+1")

def error_line(num, city, district, addr, code, indicator, name):
    return f"{num}. Обращение №{num}\n{esc(city)}\n{esc(district)}\n{esc(addr)}\n{esc(code)}\n{indicator}\n{esc(name)}"

def ticket_card(t, u, messages):
    head = (f"🎫 ТИКЕТ #{t['id']} | {esc(u['full_name'] or u['username'])} (@{esc(u['username'])})\n"
            f"📊 Тариф: {'Активен' if (u['active_until'] or 0) > 0 else 'нет'} | Порог: {u['seeker_pct'] or u['threshold_pct']}%\n"
            f"💬 История переписки:")
    body = "\n".join(f"{'👤 Пользователь' if m['sender_type'] == 'user' else '🎧 ОПЕРАТОР'} "
                     f"({datetime.fromtimestamp(m['ts'], MSK).strftime('%H:%M')}):\n{esc(m['text'])}" for m in messages)
    return head + "\n" + (body or "—")

def subscription_card(tariff_name, until_ts, days_left):
    until = datetime.fromtimestamp(until_ts, MSK).strftime("%d.%m.%Y")
    return f"💎 МОЯ ПОДПИСКА\n📋 Текущий тариф: {esc(tariff_name)}\n📅 Статус: 🟢 Активна до {until} (осталось {days_left} дн.)"

def referral_card(link, clicks, paid, bonus):
    return (f"Приглашай друзей и забирай бонус!\n🔗 {link}\n"
            f"Перешло друзей: {clicks}\nОплатили: {paid}\nПолучено бонусов: +{bonus} ₽ на баланс")

def watchdog_card(price=0, base=0, stock=0):
    pct = round((1 - price / base) * 100) if base else 0
    return (f"🛍 WATCHDOG: 3 пустых прохода парсера подряд!\n💸 Цена по акции: {price:.0f} ₽\n"
            f"🏷 Честная регулярная: {base:.0f} ₽ (-{pct:.0f}%)\n📦 Остаток в зале: {stock:.0f} шт.")

def digest_header():
    return "🌙 НОЧНОЙ ДАЙДЖЕСТ (21:30–06:00)"
