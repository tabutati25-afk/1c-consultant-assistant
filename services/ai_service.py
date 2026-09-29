"""
Обёртка над AI-провайдером (OpenRouter / Google AI Studio, OpenAI-совместимый API).
Вся логика обращения к внешнему сервису изолирована здесь — остальной код бота не знает,
каким провайдером ИИ мы пользуемся под капотом.

Ключевое требование: НИКОГДА не даём внешней ошибке "уронить" бота.
Любое исключение конвертируется в дружелюбный ответ пользователю,
детали пишутся в лог.
"""

import logging

from openai import AsyncOpenAI, APIConnectionError, APIStatusError, APITimeoutError

from config import settings
from services.prompts import get_system_prompt

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=settings.ai_api_key, base_url=settings.ai_base_url)

FALLBACK_MESSAGE = (
    "Не удалось получить ответ от ИИ-сервиса — сейчас проблема на стороне "
    "провайдера или сети. Попробуйте, пожалуйста, ещё раз через пару минут."
)


async def get_ai_reply(role: str, history: list[dict], user_message: str) -> str:
    """
    history: [{"role": "user"/"assistant", "content": "..."}]
    Возвращает текст ответа. При любой ошибке — FALLBACK_MESSAGE, бот не падает.
    """
    messages = (
        [{"role": "system", "content": get_system_prompt(role)}]
        + history
        + [{"role": "user", "content": user_message}]
    )

    try:
        response = await _client.chat.completions.create(
            model=settings.ai_model,
            messages=messages,
            temperature=0.4,
            max_tokens=1024,
        )
        return response.choices[0].message.content or FALLBACK_MESSAGE

    except APITimeoutError:
        logger.warning("AI provider timeout")
        return FALLBACK_MESSAGE
    except (APIConnectionError, APIStatusError) as e:
        logger.error("AI provider error: %s", e)
        return FALLBACK_MESSAGE
    except Exception as e:
        logger.exception("Unexpected AI service error: %s", e)
        return FALLBACK_MESSAGE