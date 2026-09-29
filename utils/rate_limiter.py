"""
Простой in-memory rate limiter (sliding window) с эскалацией до бана.

Не требует внешних зависимостей (Redis и т.п.) — этого достаточно для
одного инстанса бота. При нарушении лимита несколько раз подряд
пользователь получает is_banned = 1 в БД.
"""
import time
from collections import defaultdict, deque

from config import settings
from services import database as db


class RateLimiter:
    def __init__(self, max_messages: int, window_seconds: int, ban_threshold: int):
        self.max_messages = max_messages
        self.window_seconds = window_seconds
        self.ban_threshold = ban_threshold
        self._hits: dict[int, deque] = defaultdict(deque)
        self._violations: dict[int, int] = defaultdict(int)

    def _prune(self, user_id: int, now: float) -> None:
        window = self._hits[user_id]
        while window and now - window[0] > self.window_seconds:
            window.popleft()

    async def check(self, user_id: int) -> tuple[bool, str | None]:
        """
        Возвращает (allowed, reason_if_blocked).
        Если превышен ban_threshold нарушений — банит пользователя в БД.
        """
        now = time.monotonic()
        self._prune(user_id, now)
        window = self._hits[user_id]

        if len(window) >= self.max_messages:
            self._violations[user_id] += 1
            if self._violations[user_id] >= self.ban_threshold:
                await db.set_banned(user_id, True)
                return False, (
                    "Вы превысили лимит сообщений слишком много раз и были "
                    "заблокированы. Обратитесь к администратору."
                )
            return False, (
                f"Слишком много сообщений подряд. Подождите немного "
                f"(лимит: {self.max_messages} сообщений / {self.window_seconds} сек)."
            )

        window.append(now)
        return True, None


rate_limiter = RateLimiter(
    max_messages=settings.rate_limit_messages,
    window_seconds=settings.rate_limit_window_seconds,
    ban_threshold=settings.ban_threshold,
)
