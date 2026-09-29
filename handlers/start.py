"""
/start и выбор роли пользователя (HR / бухгалтер / разработчик).
"""
import logging

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
)

from services import database as db
from services.prompts import ROLE_LABELS

logger = logging.getLogger(__name__)
router = Router(name="start")

WELCOME_TEXT = (
    "👋 Здравствуйте! Я — ИИ-консультант по 1С:ЗУП и 1С:ERP.\n\n"
    "Отвечаю на практические вопросы по кадровому учёту, расчёту зарплаты "
    "и разработке в 1С. Чтобы ответы были точнее, выберите вашу роль:\n\n"
    f"💬 Бесплатно: до {db.DAILY_LIMIT} вопросов в день"
)

WELCOME_IMAGE_PATH = "image/welcome.png"


def _role_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"role:{key}")]
        for key, label in ROLE_LABELS.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(CommandStart())
async def handle_start(message: Message) -> None:
    await db.upsert_user(message.from_user.id, message.from_user.username)
    try:
        await message.answer_photo(
            photo=FSInputFile(WELCOME_IMAGE_PATH),
            caption=WELCOME_TEXT,
            reply_markup=_role_keyboard(),
        )
    except Exception:
        # Если картинка недоступна (например, не задеплоилась) — не роняем бота,
        # просто отправляем текстовое приветствие как раньше.
        logger.exception("Не удалось отправить welcome-изображение, отправляю текстом")
        await message.answer(WELCOME_TEXT, reply_markup=_role_keyboard())


@router.message(Command("role"))
async def handle_role_command(message: Message) -> None:
    await message.answer("Выберите роль:", reply_markup=_role_keyboard())


@router.callback_query(F.data.startswith("role:"))
async def handle_role_selected(callback: CallbackQuery) -> None:
    role = callback.data.split(":", 1)[1]
    if role not in ROLE_LABELS:
        await callback.answer("Неизвестная роль", show_alert=True)
        return

    await db.set_user_role(callback.from_user.id, role)

    confirmation_text = (
        f"✅ Роль установлена: {ROLE_LABELS[role]}\n\n"
        f"Можете задавать вопрос — я буду отвечать с учётом вашей специализации.\n"
        f"Команды: /role — сменить роль, /reset — очистить историю диалога."
    )

    try:
        # Сработает, если исходное сообщение было фото (после /start)
        await callback.message.edit_caption(caption=confirmation_text)
    except Exception:
        # Сработает, если исходное сообщение было текстовым (после /role)
        await callback.message.edit_text(confirmation_text)

    await callback.answer()


@router.message(Command("reset"))
async def handle_reset(message: Message) -> None:
    await db.clear_history(message.from_user.id)
    await message.answer("🧹 История диалога очищена. Начнём с чистого листа.")