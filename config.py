"""
Централизованная конфигурация проекта.
Все секреты берутся ТОЛЬКО из переменных окружения (.env), никогда не хардкодятся.
"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get_env(name: str, required: bool = True, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(
            f"Переменная окружения {name} не задана. Проверь файл .env "
            f"(см. .env.example для образца)."
        )
    return value


@dataclass(frozen=True)
class Settings:
    bot_token: str
    ai_api_key: str
    ai_base_url: str
    ai_model: str
    admin_id: int
    db_path: str
    max_context_messages: int
    rate_limit_messages: int
    rate_limit_window_seconds: int
    ban_threshold: int


def load_settings() -> Settings:
    return Settings(
        bot_token=_get_env("BOT_TOKEN"),
        ai_api_key=_get_env("AI_API_KEY"),
        ai_base_url=_get_env(
            "AI_BASE_URL", required=False, default="https://openrouter.ai/api/v1"
        ),
        ai_model=_get_env(
            "AI_MODEL", required=False, default="anthropic/claude-3.5-sonnet"
        ),
        admin_id=int(_get_env("ADMIN_ID", required=False, default="0")),
        db_path=_get_env("DB_PATH", required=False, default="bot.db"),
        max_context_messages=int(
            _get_env("MAX_CONTEXT_MESSAGES", required=False, default="12")
        ),
        rate_limit_messages=int(
            _get_env("RATE_LIMIT_MESSAGES", required=False, default="8")
        ),
        rate_limit_window_seconds=int(
            _get_env("RATE_LIMIT_WINDOW_SECONDS", required=False, default="10")
        ),
        ban_threshold=int(_get_env("BAN_THRESHOLD", required=False, default="3")),
    )


settings = load_settings()