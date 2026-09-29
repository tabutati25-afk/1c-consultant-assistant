"""
Основной обработчик текстовых сообщений: rate limiting -> квота -> контекст
из БД -> запрос к ИИ -> сохранение диалога.

process_question() вынесена отдельно, чтобы её могли переиспользовать другие
обработчики (например, voice.py — после распознавания речи).
"""
import logging

from aiogram import Router, F
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
)

from config import settings
from services import database as db
from services.ai_service import get_ai_reply
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)
router = Router(name="chat")

# Ответы длиннее этого порога дополнительно получают кнопку "Скачать .txt"
LONG_REPLY_THRESHOLD = 500


def _build_reply_keyboard(message_id: int, reply_length: int) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text="👍", callback_data=f"fb:up:{message_id}"),
        InlineKeyboardButton(text="👎", callback_data=f"fb:down:{message_id}"),
    ]
    if reply_length > LONG_REPLY_THRESHOLD:
        row.append(
            InlineKeyboardButton(text="📄 Скачать .txt", callback_data=f"dl:{message_id}")
        )
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def process_question(message: Message, user_text: str) -> None:
    """
    Общая логика ответа на вопрос пользователя, независимо от того, пришёл
    ли он текстом или голосовым сообщением (уже распознанным в текст).
    """
    user_id = message.from_user.id

    try:
        if await db.is_banned(user_id):
            await message.answer(
                "🚫 Ваш аккаунт заблокирован за нарушение лимитов запросов."
            )
            return

        allowed, reason = await rate_limiter.check(user_id)
        if not allowed:
            await message.answer(f"⏳ {reason}")
            return

        await db.upsert_user(user_id, message.from_user.username)

        quota_ok, remaining = await db.check_and_consume_quota(user_id)
        if not quota_ok:
            await message.answer(
                "🔒 Вы исчерпали дневной лимит сообщений "
                f"({db.DAILY_LIMIT}/день).\n\n"
                "Лимит обновляется каждый день — возвращайтесь завтра."
            )
            return

        role = await db.get_user_role(user_id)

        await message.bot.send_chat_action(message.chat.id, "typing")

        history = await db.get_recent_messages(user_id, settings.max_context_messages)
        reply = await get_ai_reply(role, history, user_text)

        await db.add_message(user_id, "user", user_text)
        assistant_msg_id = await db.add_message(user_id, "assistant", reply)

        keyboard = _build_reply_keyboard(assistant_msg_id, len(reply))

        # Мягкое напоминание о приближении лимита — только в отображаемом
        # тексте, в БД сохраняется чистый ответ без этой приписки.
        display_reply = reply
        if 0 < remaining <= 3:
            display_reply += f"\n\n<i>Осталось сообщений на сегодня: {remaining}.</i>"

        await message.answer(display_reply, reply_markup=keyboard)

    except Exception:
        # Идеальный try/catch верхнего уровня: что бы ни случилось,
        # пользователь получает вменяемый ответ, а бот не падает.
        logger.exception("Unhandled error while processing message from %s", user_id)
        await message.answer(
            "⚠️ Произошла внутренняя ошибка при обработке запроса. "
            "Мы уже знаем о проблеме — попробуйте, пожалуйста, ещё раз."
        )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text_message(message: Message) -> None:
    await process_question(message, message.text)


@router.callback_query(F.data.startswith("fb:"))
async def handle_feedback(callback: CallbackQuery) -> None:
    _, rating, msg_id = callback.data.split(":")
    await db.set_message_rating(int(msg_id), rating)
    await callback.answer("Спасибо за оценку! 🙌" if rating == "up" else "Спасибо, учтём 🙏")


@router.callback_query(F.data.startswith("dl:"))
async def handle_download(callback: CallbackQuery) -> None:
    msg_id = int(callback.data.split(":", 1)[1])
    content = await db.get_message_content(msg_id)
    if not content:
        await callback.answer("Не удалось найти текст ответа.", show_alert=True)
        return

    file = BufferedInputFile(content.encode("utf-8"), filename="answer.txt")
    await callback.message.answer_document(file, caption="📄 Ваш ответ в текстовом файле")
    await callback.answer()
