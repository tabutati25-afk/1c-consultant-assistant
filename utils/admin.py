"""
Команды для администратора бота (ID задаётся через ADMIN_ID в .env).
"""
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from config import settings
from services import database as db

router = Router(name="admin")


def _is_admin(user_id: int) -> bool:
    return settings.admin_id and user_id == settings.admin_id


@router.message(Command("stats"))
async def handle_stats(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        return  # молча игнорируем — не палим наличие команды посторонним

    stats = await db.get_stats()
    await message.answer(
        "📊 Статистика бота:\n"
        f"Пользователей: {stats['total_users']}\n"
        f"Заблокировано: {stats['banned_users']}\n"
        f"Сообщений в истории: {stats['total_messages']}\n"
        f"👍 {stats['likes']} / 👎 {stats['dislikes']}"
    )
