# bot/uifix.py v1.0 — авто-кнопка «Назад» при вводе, отмена ввода, безопасные edit'ы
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
    """1) под каждым приглашением ввода — кнопка Назад; 2) edit'ы не падают."""
    orig_answer = Message.answer
    orig_edit = Message.edit_text

    async def answer(self, *a, **kw):
        try:
            if kw.get("reply_markup") is None:
                ctx = dp.fsm.resolve_context(bot, self.chat.id, self.chat.id)
                if await ctx.get_state():
                    kw["reply_markup"] = kb.back("fsm:cancel")
        except Exception:
            pass
        return await orig_answer(self, *a, **kw)

    async def edit_text(self, *a, **kw):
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
    logger.info("[UIfix] авто-Назад и безопасные edit'ы включены")
