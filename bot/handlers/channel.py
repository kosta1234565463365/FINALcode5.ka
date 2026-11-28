# bot/handlers/channel.py v1.1 CANON — канал: привязка, посты, отложка +10 мин, правка вышедших, UTM, авто-плашка
import asyncio
from datetime import datetime
from aiogram import Router, F
from aiogram.types import (Message, CallbackQuery, InlineKeyboardMarkup,
                           InlineKeyboardButton, InputMediaPhoto)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StateFilter

from core import db, audit
from core import config as cfg
from bot import keyboards as kb, fsm
from bot.handlers.start import role_of

router = Router()
_CUR = {}

def _ok(cb): return role_of(cb.from_user.id) in ("owner", "admin")

def _chan():
    c = db.get_conn(); r = c.execute("SELECT * FROM channel_config WHERE id=1").fetchone(); c.close(); return r

@router.callback_query(F.data == "chan:main")
async def cmain(cb: CallbackQuery):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    ch = _chan()
    await cb.message.edit_text(f"📢 КОНТЕНТ И КАНАЛ\nКанал: @{ch['channel_username'] or 'не привязан'}",
                               reply_markup=kb.channel_kb())
    await cb.answer()

@router.callback_query(F.data == "chan:bind")
async def cbind(cb: CallbackQuery, state: FSMContext):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    ch = _chan()
    await state.set_state(fsm.Channel.post_text); await state.update_data(ctx="bind")
    await cb.message.edit_text(
        f"🔗 Канал сейчас: @{ch['channel_username'] or 'не привязан'}\n"
        "Добавьте бота админом канала и пришлите @username канала "
        "(или перешлите любое сообщение из канала):")
    await cb.answer()

@router.callback_query(F.data == "chan:new")
async def cnew(cb: CallbackQuery, state: FSMContext):
    if not _ok(cb): await cb.answer("Нет доступа", show_alert=True); return
    await state.set_state(fsm.Channel.post_text); await state.update_data(ctx="new")
    await cb.message.edit_text("✍️ Пришлите текст поста (можно с фото одним сообщением):"); await cb.answer()

@router.message(StateFilter(fsm.Channel.post_text))
async def cpost_in(m: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("ctx") == "bind":
        await state.clear()
        chat = None
        if m.forward_from_chat is not None and m.forward_from_chat.type == "channel":
            chat = m.forward_from_chat
        else:
            try: chat = await m.bot.get_chat((m.text or "").strip())
            except Exception:
                await m.answer("Не нашёл канал. Проверьте @username и права бота."); return
        c = db.get_conn()
        c.execute("UPDATE channel_config SET channel_id=?, channel_username=?, is_active=1, bound_at=? WHERE id=1",
                  (chat.id, chat.username or "", db.now_ts()))
        c.commit(); c.close()
        audit.log(m.from_user.id, "channel_bound", "channel", chat.id)
        await m.answer(f"✅ Канал привязан: @{chat.username}", reply_markup=kb.back("chan:main"))
        return
    await state.clear()
    photo = m.photo[-1].file_id if m.photo else ""
    c = db.get_conn()
    cur = c.execute("INSERT INTO posts (text,media_url,author_id,status,created_at) VALUES(?,?,?,'draft',?)",
                    ((m.text or m.caption or "")[:4000], photo, m.from_user.id, db.now_ts()))
    pid = cur.lastrowid; c.commit(); c.close()
    _CUR[m.from_user.id] = pid
    audit.log(m.from_user.id, "post_created", "post", pid)
    await m.answer(f"📝 Пост #{pid} готов. «🚀 Опубликовать» = отложка +{cfg.POST_EDIT_WINDOW_MIN} минут (окно правки).",
                   reply_markup=kb._kb([("🚀 Опубликовать", "chan:pub")]))

@router.callback_query(F.data == "chan:pub")
async def cpub(cb: CallbackQuery):
    pid = _CUR.get(cb.from_user.id)
    c = db.get_conn()
    c.execute("UPDATE posts SET status='window', scheduled_at=? WHERE id=?",
              (db.now_ts() + cfg.POST_EDIT_WINDOW_MIN * 60, pid))
    c.commit(); c.close()
    audit.log(cb.from_user.id, "post_window", "post", pid)
    await cb.message.edit_text(f"⏰ Пост #{pid} встанет в канал через {cfg.POST_EDIT_WINDOW_MIN} минут, если не нажать кнопки:",
                               reply_markup=kb.post_window_kb())
    await cb.answer()

@router.callback_query(F.data == "chan:now")
async def cnow(cb: CallbackQuery):
    pid = _CUR.get(cb.from_user.id)
    c = db.get_conn(); c.execute("UPDATE posts SET scheduled_at=? WHERE id=?", (db.now_ts(), pid)); c.commit(); c.close()
    await cb.message.edit_text("🚀 Публикую…"); await cb.answer()

@router.callback_query(F.data == "chan:cancel")
async def ccancel(cb: CallbackQuery):
    pid = _CUR.get(cb.from_user.id)
    c = db.get_conn(); c.execute("UPDATE posts SET status='cancelled' WHERE id=?", (pid,)); c.commit(); c.close()
    audit.log(cb.from_user.id, "post_cancelled", "post", pid)
    await cb.message.edit_text("🗑 Отменено."); await cb.answer()

@router.callback_query(F.data == "chan:time")
async def ctime(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Channel.schedule)
    await cb.message.edit_text("⏰ Введите: +30м / +1ч / или точное время ЧЧ:ММ:"); await cb.answer()

@router.message(StateFilter(fsm.Channel.schedule))
async def ctime_val(m: Message, state: FSMContext):
    await state.clear()
    pid = _CUR.get(m.from_user.id); t = (m.text or "").strip(); now = db.now_ts()
    if t.startswith("+") and t.endswith("м"): delta = int(t[1:-1]) * 60
    elif t.startswith("+") and t.endswith("ч"): delta = int(t[1:-1]) * 3600
    else:
        try:
            h, mi = map(int, t.split(":"))
            target = datetime.now(cfg.MSK).replace(hour=h, minute=mi, second=0)
            delta = int(target.timestamp()) - now
            if delta < 0: delta += 86400
        except ValueError:
            await m.answer("Формат: +30м / +1ч / ЧЧ:ММ"); return
    c = db.get_conn()
    c.execute("UPDATE posts SET status='scheduled', scheduled_at=? WHERE id=?", (now + delta, pid))
    c.commit(); c.close()
    audit.log(m.from_user.id, "post_scheduled", "post", pid)
    await m.answer(f"⏰ Пост #{pid} запланирован через {delta // 60} мин.", reply_markup=kb.back("chan:main"))

@router.callback_query(F.data == "chan:edit")
async def cedit(cb: CallbackQuery, state: FSMContext):
    pid = _CUR.get(cb.from_user.id)
    await state.set_state(fsm.Channel.edit_text); await state.update_data(pid=pid, mode="text")
    await cb.message.answer("✏️ Введите новый текст поста:"); await cb.answer()

@router.callback_query(F.data == "chan:e:text")
async def petext(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Channel.edit_text)
    await state.update_data(pid=_CUR[cb.from_user.id], published=1, mode="text")
    await cb.message.answer("📝 Введите новый текст/подпись (просмотры и реакции сохранятся):"); await cb.answer()

@router.callback_query(F.data == "chan:e:img")
async def peimg(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Channel.edit_text)
    await state.update_data(pid=_CUR[cb.from_user.id], published=1, mode="img")
    await cb.message.answer("🖼 Пришлите новую картинку:"); await cb.answer()

@router.callback_query(F.data == "chan:e:btn")
async def pebtn(cb: CallbackQuery, state: FSMContext):
    await state.set_state(fsm.Channel.edit_text)
    await state.update_data(pid=_CUR[cb.from_user.id], published=1, mode="btn")
    await cb.message.answer("🔘 Введите: текст кнопки | ссылка"); await cb.answer()

@router.message(StateFilter(fsm.Channel.edit_text))
async def pedit_val(m: Message, state: FSMContext):
    data = await state.get_data(); await state.clear()
    pid = data["pid"]; mode = data.get("mode", "text"); published = bool(data.get("published"))
    c = db.get_conn(); p = c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    ch = _chan()
    warn = ""
    if mode == "img":
        if not m.photo:
            c.close(); await m.answer("Нужно фото."); return
        fid = m.photo[-1].file_id
        c.execute("UPDATE posts SET media_url=? WHERE id=?", (fid, pid))
        if published and ch and ch["is_active"] and p["channel_message_id"]:
            try: await m.bot.edit_message_media(InputMediaPhoto(media=fid, caption=p["text"][:1024]),
                                                ch["channel_id"], p["channel_message_id"])
            except Exception as e: warn = f"⚠️ {e}"
    elif mode == "btn":
        parts = (m.text or "").split("|", 1)
        btxt = parts[0].strip(); burl = parts[1].strip() if len(parts) > 1 else ""
        c.execute("UPDATE posts SET button_text=?, button_url=? WHERE id=?", (btxt, burl, pid))
        if published and ch and ch["is_active"] and p["channel_message_id"]:
            mk = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=btxt, url=burl)]]) if btxt and burl else None
            try: await m.bot.edit_message_reply_markup(ch["channel_id"], p["channel_message_id"], reply_markup=mk)
            except Exception as e: warn = f"⚠️ {e}"
    else:
        c.execute("UPDATE posts SET text=? WHERE id=?", ((m.text or "")[:4000], pid))
        if published and ch and ch["is_active"] and p["channel_message_id"]:
            try:
                if p["media_url"]:
                    await m.bot.edit_message_caption((m.text or "")[:1024], ch["channel_id"], p["channel_message_id"])
                else:
                    await m.bot.edit_message_text((m.text or "")[:4000], ch["channel_id"], p["channel_message_id"])
            except Exception as e: warn = f"⚠️ {e}"
    c.commit(); c.close()
    audit.log(m.from_user.id, f"post_edit_{mode}", "post", pid)
    mk = kb.post_window_kb() if not published else kb.back("chan:list")
    await m.answer(warn or "✅ Пост обновлён.", reply_markup=mk)

async def _publish(bot, post):
    ch = _chan()
    if not ch or not ch["is_active"]: return False
    mk = None
    if post["button_text"]:
        url = post["button_url"]
        if not url:
            me = await bot.get_me()
            url = f"https://t.me/{me.username}?start=post_{post['id']}"
        elif "?" not in url: url += f"?start=post_{post['id']}"
        else: url += f"&start=post_{post['id']}"
        mk = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=post["button_text"], url=url)]])
    try:
        if post["media_url"]:
            msg = await bot.send_photo(ch["channel_id"], post["media_url"], caption=post["text"], reply_markup=mk)
        else:
            msg = await bot.send_message(ch["channel_id"], post["text"], reply_markup=mk)
    except Exception as e:
        db.add_alert(f"📢 Ошибка публикации поста #{post['id']}: {e}", "warn"); return False
    c = db.get_conn()
    c.execute("UPDATE posts SET status='published', channel_message_id=?, published_at=?, utm_tag=? WHERE id=?",
              (msg.message_id, db.now_ts(), f"post_{post['id']}", post["id"]))
    c.commit(); c.close()
    audit.log(post["author_id"], "post_published", "post", post["id"])
    link = f"https://t.me/{ch['channel_username']}/{msg.message_id}" if ch["channel_username"] else ""
    await bot.send_message(post["author_id"], f"✅ Опубликовано: {link}")
    return True

async def post_loop(bot):
    last_plate = 0
    while True:
        try:
            c = db.get_conn()
            rs = c.execute("SELECT * FROM posts WHERE status IN ('window','scheduled') AND scheduled_at<=?",
                           (db.now_ts(),)).fetchall()
            for p in rs:
                c.close(); await _publish(bot, p); c = db.get_conn()
            if db.now_ts() - last_plate > 300:
                last_plate = db.now_ts()
                pubs = c.execute("SELECT * FROM posts WHERE status='published' AND style GLOB '[0-9]*'").fetchall()
                ch = _chan()
                for p in pubs:
                    d = c.execute("SELECT 1 x FROM deals WHERE plu=? AND status='active'", (p["style"],)).fetchone()
                    if not d and not p["text"].startswith("⛔️"):
                        new = "⛔️ АКЦИЯ ЗАВЕРШЕНА\n" + p["text"]
                        c.execute("UPDATE posts SET text=? WHERE id=?", (new, p["id"]))
                        if ch and ch["is_active"] and p["channel_message_id"]:
                            try: await bot.edit_message_caption(new[:1024], ch["channel_id"], p["channel_message_id"])
                            except Exception:
                                try: await bot.edit_message_text(new[:4000], ch["channel_id"], p["channel_message_id"])
                                except Exception: pass
            c.commit(); c.close()
        except Exception:
            pass
        await asyncio.sleep(10)

@router.callback_query(F.data == "chan:list")
async def clist(cb: CallbackQuery):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM posts WHERE status='published' ORDER BY id DESC LIMIT ?", (cfg.POSTS_LIST,)).fetchall()
    lines = []
    for r in rs:
        clicks = c.execute("SELECT COUNT(*) c FROM post_clicks WHERE post_id=?", (r["id"],)).fetchone()["c"]
        when = datetime.fromtimestamp(r["published_at"] or r["created_at"], cfg.MSK).strftime("%d.%m %H:%M")
        lines.append(f"{when} | #{r['id']} {r['text'][:24]} | переходов: {clicks}")
    c.close()
    if not rs:
        await cb.message.edit_text("Вышедших постов пока нет.", reply_markup=kb.back("chan:main")); await cb.answer(); return
    await cb.message.edit_text("✏️ ПОСЛЕДНИЕ 15 ПОСТОВ:\n" + "\n".join(lines),
        reply_markup=kb._kb([(f"#{r['id']}", f"chan:pcard:{r['id']}") for r in rs] + [("🔙 Назад", "chan:main")]))
    await cb.answer()

@router.callback_query(F.data.startswith("chan:pcard:"))
async def pcard(cb: CallbackQuery):
    pid = int(cb.data.split(":")[2])
    _CUR[cb.from_user.id] = pid
    c = db.get_conn()
    p = c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    clicks = c.execute("SELECT COUNT(*) c FROM post_clicks WHERE post_id=?", (pid,)).fetchone()["c"]
    pay = c.execute("""SELECT COUNT(*) c FROM payments WHERE status='paid' AND user_id IN
        (SELECT user_id FROM post_clicks WHERE post_id=? AND clicked_at>=payments.created_at-604800)""", (pid,)).fetchone()["c"]
    c.close()
    await cb.message.answer(f"📊 ПОСТ #{pid}\nТекст: {p['text'][:200]}\nПереходов (UTM): {clicks}\nОплат last-touch 7д: {pay}",
                            reply_markup=kb.post_edit_kb())
    await cb.answer()

@router.callback_query(F.data == "chan:e:ended")
async def peended(cb: CallbackQuery):
    pid = _CUR[cb.from_user.id]
    c = db.get_conn(); p = c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    new = "⛔️ АКЦИЯ ЗАВЕРШЕНА\n" + p["text"]
    c.execute("UPDATE posts SET text=? WHERE id=?", (new, pid)); c.commit(); c.close()
    ch = _chan()
    if ch and ch["is_active"] and p["channel_message_id"]:
        try: await cb.bot.edit_message_caption(new[:1024], ch["channel_id"], p["channel_message_id"])
        except Exception:
            try: await cb.bot.edit_message_text(new[:4000], ch["channel_id"], p["channel_message_id"])
            except Exception: pass
    audit.log(cb.from_user.id, "post_ended", "post", pid)
    await cb.answer("⛔️ Плашка поставлена", show_alert=True)

@router.callback_query(F.data == "chan:e:del")
async def pedel(cb: CallbackQuery):
    pid = _CUR[cb.from_user.id]
    await cb.message.answer("🗑 Удалить пост из канала?",
                            reply_markup=kb.confirm_kb(f"chan:delyes:{pid}", "chan:list"))
    await cb.answer()

@router.callback_query(F.data.startswith("chan:delyes:"))
async def pdelyes(cb: CallbackQuery):
    pid = int(cb.data.split(":", 1)[1])
    c = db.get_conn(); p = c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    c.execute("UPDATE posts SET status='deleted' WHERE id=?", (pid,)); c.commit(); c.close()
    ch = _chan()
    if ch and ch["is_active"] and p["channel_message_id"]:
        try: await cb.bot.delete_message(ch["channel_id"], p["channel_message_id"])
        except Exception: pass
    audit.log(cb.from_user.id, "post_deleted", "post", pid)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("🗑 Удалено", show_alert=True)
