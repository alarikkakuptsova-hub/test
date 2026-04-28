from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

import aiosqlite

_connection: aiosqlite.Connection | None = None
_db_path: str | None = None


SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS users (
        telegram_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        added_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        product_type TEXT,
        status TEXT NOT NULL,
        error_type TEXT,
        started_at TEXT NOT NULL,
        completed_at TEXT,
        contact_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS failures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        request_id INTEGER,
        error_type TEXT NOT NULL,
        notified_at TEXT NOT NULL,
        recovered INTEGER NOT NULL DEFAULT 0
    )
    """,
)


async def init(data_dir: str) -> None:
    global _connection, _db_path

    target_dir = Path(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    db_path = str(target_dir / "contacts.db")

    if _connection is not None and _db_path == db_path:
        await _ensure_schema(_connection)
        return

    await close()
    _connection = await aiosqlite.connect(db_path)
    _connection.row_factory = aiosqlite.Row
    _db_path = db_path
    await _ensure_schema(_connection)


async def init_memory() -> None:
    global _connection, _db_path

    await close()
    _connection = await aiosqlite.connect(":memory:")
    _connection.row_factory = aiosqlite.Row
    _db_path = ":memory:"
    await _ensure_schema(_connection)


async def close() -> None:
    global _connection, _db_path

    if _connection is not None:
        await _connection.close()
    _connection = None
    _db_path = None


async def is_user_allowed(telegram_id: int) -> bool:
    row = await _fetchone(
        "SELECT 1 FROM users WHERE telegram_id = ?",
        (telegram_id,),
    )
    return row is not None


async def add_user(telegram_id: int, name: str) -> None:
    await _execute(
        """
        INSERT OR REPLACE INTO users (telegram_id, name, added_at)
        VALUES (?, ?, ?)
        """,
        (telegram_id, name, _utc_now()),
    )


async def remove_user(telegram_id: int) -> None:
    await _execute("DELETE FROM users WHERE telegram_id = ?", (telegram_id,))


async def get_all_users() -> list[dict[str, Any]]:
    rows = await _fetchall("SELECT telegram_id, name, added_at FROM users ORDER BY telegram_id")
    return [_row_to_dict(row) for row in rows]


async def create_request(
    user_id: int,
    product_type: str | None = None,
    status: str = "started",
    error_type: str | None = None,
    contact_id: int | None = None,
) -> int:
    connection = await _get_connection()
    cursor = await connection.execute(
        """
        INSERT INTO requests (user_id, product_type, status, error_type, started_at, completed_at, contact_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, product_type, status, error_type, _utc_now(), None, contact_id),
    )
    await connection.commit()
    return int(cursor.lastrowid)


async def update_request(request_id: int, status: str, **kwargs: Any) -> None:
    allowed_fields = {"product_type", "error_type", "completed_at", "contact_id"}
    updates = {"status": status}

    for key, value in kwargs.items():
        if key in allowed_fields:
            updates[key] = value

    if status == "completed" and "completed_at" not in updates:
        updates["completed_at"] = _utc_now()

    assignments = ", ".join(f"{field} = ?" for field in updates)
    params = list(updates.values())
    params.append(request_id)

    await _execute(
        f"UPDATE requests SET {assignments} WHERE id = ?",
        tuple(params),
    )


async def log_failure(user_id: int, request_id: int | None, error_type: str) -> int:
    connection = await _get_connection()
    cursor = await connection.execute(
        """
        INSERT INTO failures (user_id, request_id, error_type, notified_at, recovered)
        VALUES (?, ?, ?, ?, 0)
        """,
        (user_id, request_id, error_type, _utc_now()),
    )
    await connection.commit()
    return int(cursor.lastrowid)


async def get_unrecovered_failures(since: datetime) -> list[dict[str, Any]]:
    rows = await _fetchall(
        """
        SELECT id, user_id, request_id, error_type, notified_at, recovered
        FROM failures
        WHERE recovered = 0 AND notified_at >= ?
        ORDER BY notified_at
        """,
        (since.isoformat(),),
    )
    return [_row_to_dict(row) for row in rows]


async def mark_recovered(failure_id: int) -> None:
    await _execute("UPDATE failures SET recovered = 1 WHERE id = ?", (failure_id,))


async def get_requests_for_report(date_from: date, date_to: date) -> list[dict[str, Any]]:
    start = datetime.combine(date_from, datetime.min.time()).isoformat()
    end = datetime.combine(date_to, datetime.max.time()).isoformat()
    rows = await _fetchall(
        """
        SELECT id, user_id, product_type, status, error_type, started_at, completed_at, contact_id
        FROM requests
        WHERE started_at >= ? AND started_at <= ?
        ORDER BY started_at
        """,
        (start, end),
    )
    return [_row_to_dict(row) for row in rows]


async def create_contact(name: str, phone: str | None) -> int:
    connection = await _get_connection()
    cursor = await connection.execute(
        """
        INSERT INTO contacts (name, phone, created_at)
        VALUES (?, ?, ?)
        """,
        (name, phone, _utc_now()),
    )
    await connection.commit()
    return int(cursor.lastrowid)


async def search_contact(name: str) -> dict[str, Any] | None:
    row = await _fetchone(
        """
        SELECT id, name, phone, created_at
        FROM contacts
        WHERE lower(name) = lower(?)
        ORDER BY id DESC
        LIMIT 1
        """,
        (name,),
    )
    return _row_to_dict(row) if row is not None else None


async def _ensure_schema(connection: aiosqlite.Connection) -> None:
    for statement in SCHEMA:
        await connection.execute(statement)
    await connection.commit()


async def _fetchone(query: str, params: tuple[Any, ...] = ()) -> aiosqlite.Row | None:
    connection = await _get_connection()
    cursor = await connection.execute(query, params)
    return await cursor.fetchone()


async def _fetchall(query: str, params: tuple[Any, ...] = ()) -> list[aiosqlite.Row]:
    connection = await _get_connection()
    cursor = await connection.execute(query, params)
    return await cursor.fetchall()


async def _execute(query: str, params: tuple[Any, ...] = ()) -> None:
    connection = await _get_connection()
    await connection.execute(query, params)
    await connection.commit()


async def _get_connection() -> aiosqlite.Connection:
    if _connection is None:
        raise RuntimeError("Database is not initialized. Call init() first.")
    return _connection


def _row_to_dict(row: aiosqlite.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _utc_now() -> str:
    return datetime.now().isoformat()
