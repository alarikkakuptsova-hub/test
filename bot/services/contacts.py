from __future__ import annotations

from typing import Any

from bot import db


async def search_contact(name: str) -> dict[str, Any] | None:
    connection = await db._get_connection()
    cursor = await connection.execute(
        """
        SELECT id, name, phone, created_at
        FROM contacts
        WHERE lower(name) LIKE lower(?)
        ORDER BY id ASC
        LIMIT 1
        """,
        (f"%{name}%",),
    )
    row = await cursor.fetchone()
    return db._row_to_dict(row) if row is not None else None


async def create_contact(name: str, phone: str | None) -> int:
    return await db.create_contact(name, phone)
