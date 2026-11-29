# bot/uifix.py v1.1 — авто-Назад на answer И edit, дедуп приглашений ввода, отмена, безопасные edit'ы
import logging
from aiogram import Router, F
from aiogram.filters import StateFilter, Command
from aiogram.types import Message, CallbackQuery
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext

from bot import keyboards as kb
from bot.handlers.start import show_main

logger = logging.getLogger(__name__)
router = Router()
CANCEL_WORDS = {"назад", "отмена", "cancel", "/cancel", "⬅️ назад", "🔙 назад"}
_LAST_PROMPT = {}


def _is_back_only(markup):
    try:
        rows = markup.inline_keyboard
        return len(rows) == 1 and len(rows[0]) == 1 and rows[0][0].callback_data in ("fsm:cancel", "main:back")
    except Exception:
        return False


@router.callback_query(F.data == "fsm:cancel")
async def fsm_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_main(cb.bot, cb.from_user.id)
    await cb.answer("Ввод отменён")


@router.message(Command("cancel"))
async def cmd_cancel(m: Message, state: FSMContext):
    await state.clear()
    await show_main(m.bot, m.from_user.id)
    await m.answer("Ввод отменён.")


@router.message(StateFilter("*"), F.text.lower().in_(CANCEL_WORDS))
async def word_cancel(m: Message, state: FSMContext):
    await state.clear()
    await show_main(m.bot, m.from_user.id)
    await m.answer("Ввод отменён.")


def install(bot, dp):
    orig_answer = Message.answer
    orig_edit = Message.edit_text

    async def _state_active(self):
        try:
            ctx = dp.fsm.resolve_context(bot, self.chat.id, self.chat.id)
            return bool(await ctx.get_state())
        except Exception:
            return False

    async def answer(self, *a, **kw):
        active = await _state_active(self)
        if active and (kw.get("reply_markup") is None or _is_back_only(kw.get("reply_markup"))):
            kw["reply_markup"] = kb.back("fsm:cancel")
            old = _LAST_PROMPT.get(self.chat.id)
            if old:
                try: await bot.delete_message(self.chat.id, old)
                except Exception: pass
            m = await orig_answer(self, *a, **kw)
            _LAST_PROMPT[self.chat.id] = m.message_id
            return m
        return await orig_answer(self, *a, **kw)

    async def edit_text(self, *a, **kw):
        active = await _state_active(self)
        if active and kw.get("reply_markup") is None:
            kw["reply_markup"] = kb.back("fsm:cancel")
        try:
            return await orig_edit(self, *a, **kw)
        except TelegramBadRequest as e:
            s = str(e)
            if "message is not modified" in s:
                return None
            if "no text in the message" in s or "message can't be edited" in s or "message to edit not found" in s:
                safe = {k: v for k, v in kw.items() if k in ("reply_markup", "parse_mode", "disable_web_page_preview")}
                return await self.answer(*a, **safe)
            raise

    Message.answer = answer
    Message.edit_text = edit_text
    logger.info("[UIfix] авто-Назад (answer+edit), дедуп приглашений, безопасные edit'ы включены")
