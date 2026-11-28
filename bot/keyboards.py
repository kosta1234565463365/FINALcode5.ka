# bot/keyboards.py v3.0 CANON — меню 7 ролей + контекстные кнопки + alias'ы совместимости
from aiogram.utils.keyboard import InlineKeyboardBuilder

CATS = ["🥨 Снеки и чипсы", "🥖 Хлеб и выпечка", "🥤 Вода и напитки", "🍫 Сладости",
        "🍱 Готовая еда", "🥟 Замороженные продукты", "🥛 Молочные продукты, яйца",
        "🍏 Овощи, фрукты, орехи", "🍝 Бакалея", "🥩 Мясо, птица, колбасы",
        "🐟 Рыба и морепродукты", "🥑 Здоровый выбор", "🧸 Детские товары",
        "🧼 Бытовая химия, уборка", "💄 Красота, гигиена, аптека", "🐾 Для животных",
        "🏡 Кухня, дом, дача", "🌿 Сезонные и прочие"]

def _kb(btns, w=1):
    b = InlineKeyboardBuilder()
    for t, d in btns: b.button(text=t, callback_data=d)
    b.adjust(w); return b.as_markup()

def back(to="main:back"): return _kb([("🔙 Назад", to)])

def main_menu(role, on_shift=False, muted=False, unread=0):
    if role == "owner":
        return _kb([("📊 Статистика", "stats:main"), (f"🔔 Мои уведомления({unread})", "owner:alerts"),
                    ("🎛 Фильтры", "filt:main"), ("❌ Сбросить фильтры", "filt:reset"),
                    ("⚙️ Настройка тарифов", "tar:list"), ("🔑 Доступы", "access:main"),
                    ("👥 Контроль команды", "team:main"), ("🏪 Управление магазинами", "stores:main"),
                    ("🌊 Массовые скидки", "mass:list"), ("✏️ Переделать текст", "txt:list"),
                    ("💼 Бухгалтерия", "acc:main"), ("🔄 Смена роли", "owner:switch"),
                    ("🎛 Симуляторы", "sim:main"), ("🧪 Тестирование", "test:main"),
                    ("📡 Массовый прозвон", "call:main"), ("⚙️ Програмирование", "prog:main")], 2)
    if role == "admin":
        return _kb([("🎛 Фильтры", "filt:main"), ("❌ Сбросить фильтры", "filt:reset"),
                    ("🔑 Доступы", "access:main"), ("👥 Контроль команды", "team:main"),
                    ("🏪 Управление магазинами", "stores:main"), ("🔄 Сменить роль", "admin:switch"),
                    ("🎛 Симулятор", "sim:main"), ("🧪 Тестирование", "test:main"),
                    ("🌊 Массовые скидки", "mass:list"), ("✏️ Переделать текст", "txt:list"),
                    ("⚙️ Парсер и Сервер (RAM / Логи)", "prog:main"), ("📦 Бэкап базы и кода (.zip)", "prog:backup")], 2)
    if role == "tester":
        return _kb([("🧾 Начать тестирование", "tester:start"), ("📊 Моя статистика тестирования", "tester:stats")])
    if role == "operator":
        return _kb([("📥 Открытые обращения", "op:open"), ("🗂 Архив обращений (Поиск)", "op:archive"),
                    ("📖 Шаблоны ответов", "op:templates"), ("📋 Актуальные Тарифы", "op:tariffs"),
                    ("🟢 На смене" if not on_shift else "🔴 Не на смене", "op:shift")])
    if role == "accountant":
        return _kb([("💼 Бухгалтерия", "acc:main")])
    # user / sim
    return _kb([("🧭 Искатель скидок", "user:seeker"), ("🎯 Радар", "user:radar"),
                ("🔥 Актуальные скидки", "user:actual"), ("🏪 Выбрать магазины", "user:stores"),
                ("💎 Моя подписка", "user:subs"), ("🎁 Бонус за друга", "user:ref"),
                ("🆘 Поддержка", "user:help"),
                ("🔔 Возобновить уведомления" if muted else "🔕 Остановить уведомления", "user:mute")])

# --- пользователь ---
def seeker_kb(pct): return _kb([(f"{p}%", f"user:sp:{p}") for p in range(10, 100, 10)] +
                               [("✏️ Ввести вручную", "user:sp:m"), ("📂 Выбрать каталог", "user:cats"), ("🔙 Назад", "main:back")], 3)
def cats_kb(on): return _kb([(f"{'✅' if c in on else '❌'} {c}", f"user:cat:{i}") for i, c in enumerate(CATS)] +
                            [("❌ Выключить все", "user:cats:off"), ("🔙 Назад", "user:seeker")])
def radar_kb(items, all_on):
    b = [(f"{'🟢' if i['enabled'] else '❌'} {i['query']}", f"user:rt:{i['id']}") for i in items]
    b += [("➕ Выбрать каталог", "user:rcats"), ("❌ Выключить" if all_on else "✅ Включить", "user:rall"),
          ("🎚 % реагирования", "user:rp"), ("🔙 Назад", "main:back")]
    return _kb(b)
def radar_pct_kb(): return _kb([(f"{p}%", f"user:rp:{p}") for p in (5, 10, 15, 20, 25, 30, 50, 70, 80, 100)] +
                               [("✏️ Ввести вручную", "user:rp:m"), ("🔙 Назад", "user:radar")], 3)
def nums_kb(nums, page=0, pages=1, prefix="user:an"):
    b = [(str(n), f"{prefix}:{n}") for n in nums]
    if pages > 1: b += [("⬅️", f"{prefix}:p:{max(0, page - 1)}"), ("➡️", f"{prefix}:p:{min(pages - 1, page + 1)}")]
    b += [("🔙 Назад", "main:back")]
    return _kb(b, 5)
def card_kb(plu, hidden=False, staff=False):
    b = []
    if hidden: b.append(("🔄 Проверить актуальность", f"user:refresh:{plu}"))
    if staff: b += [("👷 На тест", f"test:assign:{plu}"), ("✍️ Упаковать пост", f"chan:pack:{plu}")]
    b += [("🟨 Показать штрихкод", f"user:bc:{plu}"), ("⚠️ Обнаружена ошибка", f"user:err:{plu}"),
          ("🔥 Актуальные акции", "user:actual")]
    return _kb(b)
def barcode_kb(plu, shown): return _kb([("🙈 Свернуть штрихкод" if shown else "🟨 Показать штрихкод", f"user:bc:{plu}")])
def stores_user_kb(): return _kb([("➕ Добавить", "user:st:add"), ("➖ Убрать", "user:st:del"), ("🔙 Назад", "main:back")])

# --- магазины / доступы / команда ---
def stores_menu_kb(): return _kb([("🟣 Пятёрочка", "stores:net:5ka"), ("🔴 Магнит", "stores:net:magnit"),
                                  ("🟡 Дикси", "stores:net:dixy"), ("🔙 Назад", "main:back")])
def stores_net_kb(): return _kb([("➕ Добавить магазин в сеть", "stores:add"), ("⏸ Поставить на паузу", "stores:pause"),
                                 ("▶️ Снять с паузы", "stores:unpause"), ("🗑 Удалить из сети", "stores:del"),
                                 ("⏰ Будильники", "stores:alarm"), ("💥 Сломанные", "stores:broken"),
                                 ("🔍 Поиск магазина", "stores:search"), ("🔙 Назад", "stores:main")])
def store_card_kb(status, owner):
    b = [("📜 История статусов", f"stores:hist"), ("👷 Задание тестировщику", "stores:task")]
    if status == "paused": b.append(("▶️ Снять с паузы", "stores:unpause:this"))
    elif status in ("alarm", "broken"): b += [("✅ Обработан", "stores:done"), ("⏸ Пауза", "stores:pause:this")]
    else: b += [("⏸ Пауза", "stores:pause:this"), ("🗑 Удалить", "stores:del:this")]
    b.append(("🔙 Назад", "stores:net"))
    return _kb(b)
def access_kb(): return _kb([("🔢 Коды", "access:codes"), ("🎫 Выдать доступ", "access:grant"),
                             ("👥 Сотрудники", "access:staff"), ("🔙 Назад", "main:back")])
def codes_kb(): return _kb([("⏸ Код на паузу", "access:code:pause"), ("🗑 Код на удаление", "access:code:del"), ("🔙 Назад", "access:main")])
def grant_kb(owner):
    b = [("🛡 Администратор", "access:role:admin")] if owner else []
    b += [("🧪 Тестировщик", "access:role:tester"), ("🎭 Пользователь(симуляции)", "access:role:sim")] if owner else \
         [("🧪 Тестировщик", "access:role:tester")]
    b += [("🎧 Оператор чата поддержки", "access:role:operator")]
    if owner: b.append(("💼 Бухгалтер", "access:role:accountant"))
    b.append(("🔙 Назад", "access:main"))
    return _kb(b)
def team_kb(): return _kb([("🧪 Тестировщики", "team:testers"), ("🎧 Операторы поддержки", "team:ops"),
                           ("🛡 Администраторы", "team:admins"), ("💼 Бухгалтеры", "team:accs"), ("🔙 Назад", "main:back")])
def testers_kb(): return _kb([("🎯 Назначить скидку", "team:assign_deal"), ("📨 Назначить обращение", "team:assign_err"),
                              ("📝 Назначить задание", "team:assign_task"), ("🔙 Назад", "team:main")])
def pick_staff_kb(rows, prefix): return _kb([(f"{i}. {r['full_name']} ({r['role']})", f"{prefix}:{r['user_id']}")
                                            for i, r in enumerate(rows, 1)] + [("🔙 Назад", "team:main")])

# --- тестирование / тестировщик ---
def testing_kb(pct): return _kb([(f"%скидки ({pct})", "test:pct"), ("🧾 Начать тестирование", "test:start"),
                                 ("🔴 Ошибки от тестирования", "test:errors:t"), ("👤 Ошибки от пользователей", "test:errors:u"),
                                 ("🗂 Архив обращений", "test:archive"), ("🔙 Назад", "main:back")])
def test_pct_kb(): return _kb([(f"{p}", f"test:p:{p}") for p in range(10, 100, 10)] +
                              [("✏️ Вручную", "test:p:m"), ("🔙 Назад", "test:main")], 3)
def error_card_kb(assigned):
    b = [("👷 Сменить" if assigned else "👷 Назначить тестировщику", "test:assign")]
    b += [("✅ Обработано", "test:done"), ("👁 Карточка", "test:card"), ("🔙 Назад", "test:main")]
    return _kb(b)
def tester_start_kb(): return _kb([("📋 Мои задания", "tester:tasks"), ("🆓 Свободное тестирование", "tester:free"), ("🔙 Назад", "main:back")])
def tester_card_kb(plu): return _kb([("🟨 Показать штрихкод", f"tester:bc:{plu}"), ("🔙 Назад", "tester:list")])
def tsd_kb(): return _kb([("🚫 Нет ТСД", "tester:tsd:none")])
def paper_kb(): return _kb([("🚫 Нет бумажного ценника", "tester:paper:none")])
def promo_kb(): return _kb([("Нет акций", "tester:promo:0"), ("Нужна карта Х5", "tester:promo:1"),
                            ("1+1", "tester:promo:2"), ("2+1", "tester:promo:3"), ("% от 2шт", "tester:promo:4"),
                            ("% от 3шт", "tester:promo:5"), ("% от 4шт", "tester:promo:6")], 2)
def finish_kb(): return _kb([("🏁 Завершить проверку", "tester:finish"), ("🔙 Назад", "tester:list")])

# --- оператор / бухгалтер / статистика / фильтры ---
def ticket_kb(tid): return _kb([("✍️ Ответить", f"op:reply:{tid}"), ("⚙️ Настройки клиента", f"op:cfg:{tid}"),
                                ("+3 дня", f"op:comp:{tid}"), ("✅ Закрыть тикет", f"op:close:{tid}")], 2)
def stars_kb(tid): return _kb([(f"{'⭐' * i}", f"op:rate:{tid}:{i}") for i in range(1, 6)] + [("⏭ Пропустить", f"op:rate:{tid}:0")], 5)
def acc_kb(owner):
    b = [("🧾 Чеки и «Мой налог»", "acc:receipts"), ("↩️ Возврат", "acc:refunds"),
         ("🏛 Налоги и Календарь", "acc:tax"), ("🔍 Поиск платежа", "acc:search"), ("📥 Реестр .xlsx", "acc:xlsx")]
    if owner: b.insert(0, ("📝 Дать задание Бухгалтеру", "acc:task"))
    b.append(("🔙 Назад", "main:back"))
    return _kb(b, 2)
def stats_periods_kb(active): return _kb([("✅ Сегодня" if active == "d" else "Сегодня", "stats:p:d"),
                                          ("✅ 7 дней" if active == "7" else "7 дней", "stats:p:7"),
                                          ("✅ 30 дней" if active == "30" else "30 дней", "stats:p:30"),
                                          ("✅ Всё время" if active == "all" else "Всё время", "stats:p:all")], 4)
def stats_slices_kb(): return _kb([("👥 Аудитория", "stats:s:aud"), ("💰 Финансы и Чеки", "stats:s:fin"),
                                   ("🏪 Магазины", "stats:s:stores"), ("🔥 Скидки и Радар", "stats:s:deals"),
                                   ("🎧 Поддержка", "stats:s:sup"), ("🧪 Тестировщики", "stats:s:test"),
                                   ("🛡 Админы", "stats:s:adm"), ("⚙️ Парсер и Симуляторы", "stats:s:sys"),
                                   ("📡 Массовый прозвон", "stats:s:call"), ("📥 Скачать Excel (.xlsx)", "stats:xlsx"),
                                   ("🔙 Назад в меню", "main:back")], 2)
def filters_kb(): return _kb([("🏪 Магазин", "filt:set:store"), ("🏙 Город/Регион", "filt:set:city"),
                              ("🧭 Округ/Район", "filt:set:district"), ("🛒 Торговая сеть", "filt:set:net"),
                              ("❌ Сбросить фильтры", "filt:reset"), ("🔙 Назад", "main:back")])

# --- тарифы / канал / прозвон / пульт / симы ---
def tariffs_kb(rows): return _kb([(f"{'🟢' if r['is_active'] else '🔴'} {r['name']}", f"tar:edit:{r['id']}") for r in rows] +
                                 [("➕ Создать тариф", "tar:new"), ("🔙 Назад", "main:back")])
def tariff_edit_kb(): return _kb([("✏️ Название", "tar:f:name"), ("💰 Цена", "tar:f:price"), ("📅 Срок", "tar:f:days"),
                                  ("🏪 Лимит магазинов", "tar:f:stores"), ("🎯 Лимит радаров", "tar:f:radars"),
                                  ("💾 Сохранить и опубликовать", "tar:save"), ("🔴 Скрыть", "tar:hide"),
                                  ("🗑 Удалить", "tar:del"), ("🔙 Назад", "tar:list")], 2)
def channel_kb(): return _kb([("✍️ Упаковать пост", "chan:new"), ("✏️ Редактировать вышедшие", "chan:list"),
                              ("🔗 Привязка канала", "chan:bind"), ("🔙 Назад", "main:back")])
def post_window_kb(): return _kb([("🚀 Отправить сейчас", "chan:now"), ("✏️ Редактировать", "chan:edit"),
                                  ("⏰ Изменить время", "chan:time"), ("🗑 Отменить", "chan:cancel")], 2)
def post_edit_kb(): return _kb([("📝 Текст/подпись", "chan:e:text"), ("🖼 Картинка", "chan:e:img"),
                                ("🔘 Кнопка", "chan:e:btn"), ("⛔️ Акция закончилась", "chan:e:ended"),
                                ("🗑 Удалить", "chan:e:del"), ("🔙 Назад", "chan:list")], 2)
def prog_kb(): return _kb([("🔄 Обновить", "prog:main"), ("📜 Живые логи", "prog:logs"), ("🚨 Traceback-трекер", "prog:crash"),
                           ("🧹 Очистить RAM", "prog:ram"), ("🌐 Здоровье прокси", "prog:proxy"),
                           ("▶️ Внеплановый круг", "prog:wave"), ("⏸ Пауза парсера", "prog:pause"),
                           ("♻️ Рестарт бота", "prog:rb"), ("♻️ Рестарт парсера", "prog:rc"),
                           ("🗜 Сжать базу", "prog:vacuum"), ("⛔ KILL SWITCH", "prog:kill"), ("🔙 Назад", "main:back")], 2)
def sim_kb(): return _kb([("🤖 Симулятор ботов", "sim:bots"), ("🎛 Симулятор скидок", "sim:deals"),
                          ("🏪 Симулятор магазина", "sim:store"), ("🧹 Очистить данные симуляции", "sim:clean"), ("🔙 Назад", "main:back")])
def sim_store_kb(): return _kb([("🔇 Будильник (2 таймаута)", "sim:s:alarm"), ("📭 200+пустой каталог", "sim:s:empty"),
                                ("🧩 Битые цены", "sim:s:bad"), ("📉 ТСД ≥20%", "sim:s:tsd"),
                                ("👤 Ожидающий↔Активный", "sim:s:sub"), ("🔙 Назад", "sim:main")])
def confirm_kb(yes, no): return _kb([("✅ Да", yes), ("❌ Нет", no)], 2)
def alert_kb(aid, store_id=""):
    b = [("✅ Прочитано", f"owner:ack:{aid}")]
    if store_id: b += [("✅ Обработан", f"stores:done:{store_id}"), ("⏸ Пауза", f"stores:pause:{store_id}"), ("👁 Карточка", f"stores:card:{store_id}")]
    return _kb(b, 2)

# --- alias'ы совместимости со старыми обработчиками ---
def back_to_main(): return back()
def user_main_menu(): return main_menu("user")
def owner_main_menu(): return main_menu("owner")
def admin_main_menu(): return main_menu("admin")
def tester_main_menu(): return main_menu("tester")
def operator_main_menu(): return main_menu("operator")
def accountant_main_menu(): return main_menu("accountant")
def threshold_kb(): return seeker_kb(50)
def maxprice_kb(): return back()
def radar_list_kb(items): return radar_kb(items, True)
