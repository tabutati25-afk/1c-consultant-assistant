"""
Приём голосовых сообщений: скачиваем файл от Telegram, распознаём речь
локально через faster-whisper, дальше обрабатываем как обычный текстовый
вопрос.
"""
import logging
import tempfile
from pathlib import Path

from aiogram import Router, F
from aiogram.types import Message

from handlers.chat import process_question

logger = logging.getLogger(__name__)
router = Router(name="voice")

_model = None


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        logger.info("Загружаю модель распознавания речи (faster-whisper)...")
        _model = WhisperModel("base", device="cpu", compute_type="int8")
        logger.info("Модель распознавания речи загружена.")
    return _model


async def _transcribe(message: Message) -> str | None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        voice_path = Path(tmp_dir) / "voice.ogg"
        await message.bot.download(message.voice, destination=voice_path)

        try:
            model = _get_model()
            segments, _info = model.transcribe(
                str(voice_path), language="ru", vad_filter=True
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
            return text or None
        except Exception:
            logger.exception("Ошибка распознавания голосового сообщения")
            return None


@router.message(F.voice)
async def handle_voice_message(message: Message) -> None:
    await message.bot.send_chat_action(message.chat.id, "typing")

    text = await _transcribe(message)
    if not text:
        await message.answer(
            "🎙 Не удалось распознать голосовое сообщение. "
            "Попробуйте сказать чуть чётче или напишите вопрос текстом."
        )
        return

    await message.answer(f"🎙 Распознано: _{text}_")
    await process_question(message, text)