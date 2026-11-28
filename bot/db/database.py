import sqlite3
from pathlib import Path

from telegram.ext import Application


DB_PATH = Path(__file__).resolve().parents[2] / "bot.db"


def _get_or_create_dialog(
    connection: sqlite3.Connection, sender_id: int
) -> int:
    row = connection.execute(
        "SELECT id FROM dialogs WHERE sender_id = ?",
        (sender_id,),
    ).fetchone()
    if row is not None:
        return int(row[0])

    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")

    # Повторно проверяем после блокировки, чтобы не создать дубликат при гонке.
    row = connection.execute(
        "SELECT id FROM dialogs WHERE sender_id = ?",
        (sender_id,),
    ).fetchone()
    if row is not None:
        return int(row[0])

    cursor = connection.execute(
        "INSERT INTO dialogs (sender_id) VALUES (?)",
        (sender_id,),
    )
    return int(cursor.lastrowid)


# создание таблиц и перенос старых вопросов
async def create_tables(application: Application | None = None) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                role TEXT NOT NULL,
                username TEXT,
                first_name TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dialogs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dialog_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dialog_id INTEGER NOT NULL,
                sender_role TEXT NOT NULL CHECK (sender_role IN ('user', 'admin')),
                text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                source_question_id INTEGER UNIQUE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dialog_senders (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_dialog_messages_dialog_id
            ON dialog_messages (dialog_id, id)
            """
        )
        old_questions = connection.execute(
            """
            SELECT id, sender_id, text, created_at
            FROM questions
            WHERE status != 'delivery_failed'
            """
        ).fetchall()
        # Добавляем старые вопросы в историю диалогов, не дублируя их.
        for question_id, sender_id, text, created_at in old_questions:
            dialog_id = _get_or_create_dialog(connection, sender_id)
            connection.execute(
                """
                INSERT OR IGNORE INTO dialog_messages
                    (dialog_id, sender_role, text, created_at, source_question_id)
                VALUES (?, 'user', ?, ?, ?)
                """,
                (dialog_id, text, created_at, question_id),
            )


# пользователи
def save_user_role(
    telegram_id: int,
    role: str,
    username: str | None = None,
    first_name: str | None = None,
) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            INSERT INTO users (telegram_id, role, username, first_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                role = excluded.role,
                username = excluded.username,
                first_name = excluded.first_name,
                updated_at = CURRENT_TIMESTAMP
            """,
            (telegram_id, role, username, first_name),
        )


def get_role_counts() -> dict[str, int]:
    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute(
            "SELECT role, COUNT(*) FROM users GROUP BY role"
        ).fetchall()

    counts = {"Друг": 0, "Прохожий": 0, "Знакомый": 0}
    counts.update({role: count for role, count in rows})
    return counts


# вопросы
def save_question(sender_id: int, text: str) -> int:
    with sqlite3.connect(DB_PATH) as connection:
        cursor = connection.execute(
            "INSERT INTO questions (sender_id, text) VALUES (?, ?)",
            (sender_id, text),
        )
        return int(cursor.lastrowid)


def save_dialog_sender_profile(
    telegram_id: int,
    username: str | None,
    first_name: str | None,
) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            INSERT INTO dialog_senders (telegram_id, username, first_name)
            VALUES (?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                updated_at = CURRENT_TIMESTAMP
            """,
            (telegram_id, username, first_name),
        )


def get_dialog_sender_profile(
    telegram_id: int,
) -> tuple[str | None, str | None]:
    with sqlite3.connect(DB_PATH) as connection:
        row = connection.execute(
            """
            SELECT username, first_name
            FROM dialog_senders
            WHERE telegram_id = ?
            """,
            (telegram_id,),
        ).fetchone()
        if row is None:
            row = connection.execute(
                """
                SELECT username, first_name
                FROM users
                WHERE telegram_id = ?
                """,
                (telegram_id,),
            ).fetchone()
    return (str(row[0]) if row and row[0] else None,
            str(row[1]) if row and row[1] else None)


def format_dialog_sender(telegram_id: int) -> str:
    username, first_name = get_dialog_sender_profile(telegram_id)
    parts = []
    if first_name:
        parts.append(first_name)
    if username:
        parts.append(f"@{username}")
    if parts:
        return f"{' '.join(parts)} · ID {telegram_id}"
    return f"Telegram ID {telegram_id}"


def get_question(question_id: int) -> tuple[int, str] | None:
    with sqlite3.connect(DB_PATH) as connection:
        row = connection.execute(
            "SELECT sender_id, status FROM questions WHERE id = ?",
            (question_id,),
        ).fetchone()
    return (int(row[0]), str(row[1])) if row else None


# диалоги


def set_question_status(question_id: int, status: str) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "UPDATE questions SET status = ? WHERE id = ?",
            (status, question_id),
        )


def get_or_create_dialog(sender_id: int) -> int:
    with sqlite3.connect(DB_PATH) as connection:
        return _get_or_create_dialog(connection, sender_id)


def add_dialog_message(
    dialog_id: int,
    sender_role: str,
    text: str,
    source_question_id: int | None = None,
) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            INSERT INTO dialog_messages
                (dialog_id, sender_role, text, source_question_id)
            VALUES (?, ?, ?, ?)
            """,
            (dialog_id, sender_role, text, source_question_id),
        )


def get_dialog_sender_id(dialog_id: int) -> int | None:
    with sqlite3.connect(DB_PATH) as connection:
        row = connection.execute(
            "SELECT sender_id FROM dialogs WHERE id = ?",
            (dialog_id,),
        ).fetchone()
    return int(row[0]) if row else None


def get_dialogs(
    exclude_sender_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[tuple[int, int]]:
    where_clause = ""
    parameters: list[int] = []
    if exclude_sender_id is not None:
        where_clause = "WHERE d.sender_id != ?"
        parameters.append(exclude_sender_id)
    parameters.extend((limit, offset))

    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute(
            f"""
            SELECT d.id, COUNT(m.id)
            FROM dialogs AS d
            JOIN dialog_messages AS m ON m.dialog_id = d.id
            {where_clause}
            GROUP BY d.id
            ORDER BY MAX(m.id) DESC
            LIMIT ? OFFSET ?
            """,
            parameters,
        ).fetchall()
    return [(int(dialog_id), int(count)) for dialog_id, count in rows]


def count_dialogs(exclude_sender_id: int | None = None) -> int:
    where_clause = ""
    parameters: list[int] = []
    if exclude_sender_id is not None:
        where_clause = "WHERE d.sender_id != ?"
        parameters.append(exclude_sender_id)
    with sqlite3.connect(DB_PATH) as connection:
        count = connection.execute(
            f"""
            SELECT COUNT(DISTINCT d.id)
            FROM dialogs AS d
            JOIN dialog_messages AS m ON m.dialog_id = d.id
            {where_clause}
            """,
            parameters,
        ).fetchone()[0]
    return int(count)


def get_dialog_messages(
    dialog_id: int, limit: int = 10, offset: int = 0
) -> list[tuple[str, str, str]]:
    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute(
            """
            SELECT sender_role, text, created_at
            FROM dialog_messages
            WHERE dialog_id = ?
            ORDER BY id DESC
            LIMIT ?
            OFFSET ?
            """,
            (dialog_id, limit, offset),
        ).fetchall()
    return [
        (str(sender_role), str(text), str(created_at))
        for sender_role, text, created_at in reversed(rows)
    ]


def count_dialog_messages(dialog_id: int) -> int:
    with sqlite3.connect(DB_PATH) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM dialog_messages WHERE dialog_id = ?",
            (dialog_id,),
        ).fetchone()[0]
    return int(count)


def mark_dialog_questions_answered(sender_id: int) -> None:
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            UPDATE questions
            SET status = 'answered'
            WHERE sender_id = ? AND status = 'pending'
            """,
            (sender_id,),
        )
