"""
Основной обработчик текстовых сообщений: rate limiting -> квота -> контекст
из БД -> запрос к ИИ -> сохранение диалога.

process_question() вынесена отдельно, чтобы её могли переиспользовать другие
обработчики (например, voice.py — после распознавания речи).
"""
import logging

from aiogram import Router, F
from aiogram.types import Message

from config import settings
from services import database as db
from services.ai_service import get_ai_reply
from utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)
router = Router(name="chat")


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
        await db.add_message(user_id, "assistant", reply)

        if 0 < remaining <= 3:
            reply += f"\n\n<i>Осталось сообщений на сегодня: {remaining}.</i>"

        await message.answer(reply)

    except Exception:
        logger.exception("Unhandled error while processing message from %s", user_id)
        await message.answer(
            "⚠️ Произошла внутренняя ошибка при обработке запроса. "
            "Мы уже знаем о проблеме — попробуйте, пожалуйста, ещё раз."
        )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text_message(message: Message) -> None:
    await process_question(message, message.text)