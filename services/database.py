"""
Слой работы с БД (SQLite). Хранит пользователей, их роль, историю сообщений
для поддержания контекста диалога, а также дневную квоту сообщений.
"""
import aiosqlite
from contextlib import asynccontextmanager
from datetime import date

from config import settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    role TEXT NOT NULL DEFAULT 'hr',
    is_banned INTEGER NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    message_count_date TEXT NOT NULL DEFAULT (date('now')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,      -- 'user' | 'assistant'
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id, id);
"""

# Существующие базы (созданные до добавления счётчика сообщений) не имеют этих
# колонок — добавляем их при старте, если их ещё нет. ALTER TABLE ADD COLUMN
# в SQLite не поддерживает IF NOT EXISTS, поэтому проверяем вручную.
_NEW_COLUMNS = {
    "message_count": "INTEGER NOT NULL DEFAULT 0",
    # SQLite requires a constant default for ALTER TABLE ADD COLUMN — a fixed
    # past date works fine, since check_and_consume_quota() resets the
    # counter as soon as it sees a stale date.
    "message_count_date": "TEXT NOT NULL DEFAULT '1970-01-01'",
}

# Аналогичная миграция для таблицы messages — оценка ответа (👍/👎).
_NEW_MESSAGE_COLUMNS = {
    "rating": "TEXT DEFAULT NULL",
}

DAILY_LIMIT = 10  # сообщений в день на одного пользователя


async def init_db() -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.executescript(_SCHEMA)

        cursor = await db.execute("PRAGMA table_info(users)")
        existing_columns = {row[1] for row in await cursor.fetchall()}
        for col_name, col_def in _NEW_COLUMNS.items():
            if col_name not in existing_columns:
                await db.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

        cursor = await db.execute("PRAGMA table_info(messages)")
        existing_msg_columns = {row[1] for row in await cursor.fetchall()}
        for col_name, col_def in _NEW_MESSAGE_COLUMNS.items():
            if col_name not in existing_msg_columns:
                await db.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")

        await db.commit()


@asynccontextmanager
async def get_db():
    db = await aiosqlite.connect(settings.db_path)
    try:
        yield db
    finally:
        await db.close()


async def upsert_user(user_id: int, username: str | None) -> None:
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO users (user_id, username) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
            """,
            (user_id, username),
        )
        await db.commit()


async def set_user_role(user_id: int, role: str) -> None:
    async with get_db() as db:
        await db.execute(
            "UPDATE users SET role = ? WHERE user_id = ?", (role, user_id)
        )
        await db.commit()


async def get_user_role(user_id: int) -> str:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT role FROM users WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else "hr"


async def is_banned(user_id: int) -> bool:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT is_banned FROM users WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return bool(row[0]) if row else False


async def set_banned(user_id: int, banned: bool = True) -> None:
    async with get_db() as db:
        await db.execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (int(banned), user_id),
        )
        await db.commit()


async def add_message(user_id: int, role: str, content: str) -> int:
    """Возвращает id только что сохранённого сообщения — нужен для кнопок
    оценки и скачивания под конкретным ответом."""
    async with get_db() as db:
        cursor = await db.execute(
            "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content),
        )
        await db.commit()
        return cursor.lastrowid


async def get_recent_messages(user_id: int, limit: int) -> list[dict]:
    async with get_db() as db:
        cursor = await db.execute(
            """
            SELECT role, content FROM messages
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        rows = await cursor.fetchall()
        return [{"role": r[0], "content": r[1]} for r in reversed(rows)]


async def clear_history(user_id: int) -> None:
    async with get_db() as db:
        await db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        await db.commit()


# ---------------------------------------------------------------------------
# Оценка ответа (👍/👎) и получение текста для скачивания
# ---------------------------------------------------------------------------

async def set_message_rating(message_id: int, rating: str) -> None:
    async with get_db() as db:
        await db.execute(
            "UPDATE messages SET rating = ? WHERE id = ?", (rating, message_id)
        )
        await db.commit()


async def get_message_content(message_id: int) -> str | None:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT content FROM messages WHERE id = ?", (message_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None


# ---------------------------------------------------------------------------
# Дневная квота
# ---------------------------------------------------------------------------

async def check_and_consume_quota(user_id: int) -> tuple[bool, int]:
    """
    Проверяет, есть ли у пользователя лимит на сегодня, и если да —
    расходует одно сообщение из квоты.

    Возвращает (allowed, remaining):
        allowed   — можно ли отправить сообщение
        remaining — сколько сообщений останется на сегодня после этого
    """
    today = date.today().isoformat()

    async with get_db() as db:
        cursor = await db.execute(
            "SELECT message_count, message_count_date "
            "FROM users WHERE user_id = ?",
            (user_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            # На случай, если upsert_user не был вызван раньше
            await db.execute(
                "INSERT INTO users (user_id, message_count, message_count_date) "
                "VALUES (?, 1, ?)",
                (user_id, today),
            )
            await db.commit()
            return True, DAILY_LIMIT - 1

        count, count_date = row

        if count_date != today:
            count = 0  # новый день — счётчик обнуляется

        if count >= DAILY_LIMIT:
            # Сохраняем актуальную дату, даже если лимит исчерпан
            await db.execute(
                "UPDATE users SET message_count_date = ? WHERE user_id = ?",
                (today, user_id),
            )
            await db.commit()
            return False, 0

        count += 1
        await db.execute(
            "UPDATE users SET message_count = ?, message_count_date = ? "
            "WHERE user_id = ?",
            (count, today, user_id),
        )
        await db.commit()
        return True, DAILY_LIMIT - count


# ---------------------------------------------------------------------------
# Статистика (для админа)
# ---------------------------------------------------------------------------

async def get_stats() -> dict:
    async with get_db() as db:
        cursor = await db.execute("SELECT COUNT(*) FROM users")
        total_users = (await cursor.fetchone())[0]
        cursor = await db.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1")
        banned_users = (await cursor.fetchone())[0]
        cursor = await db.execute("SELECT COUNT(*) FROM messages")
        total_messages = (await cursor.fetchone())[0]
        cursor = await db.execute("SELECT COUNT(*) FROM messages WHERE rating = 'up'")
        likes = (await cursor.fetchone())[0]
        cursor = await db.execute("SELECT COUNT(*) FROM messages WHERE rating = 'down'")
        dislikes = (await cursor.fetchone())[0]
        return {
            "total_users": total_users,
            "banned_users": banned_users,
            "total_messages": total_messages,
            "likes": likes,
            "dislikes": dislikes,
        }
