"""Support tickets."""

from __future__ import annotations

import sqlite3
from typing import Optional

from .. import db

OPEN = "open"
ANSWERED = "answered"
CLOSED = "closed"

ICONS = {OPEN: "🟡", ANSWERED: "💬", CLOSED: "✅"}


def open_ticket(user_id: int, body: str) -> int:
    now = db.now()
    cursor = db.execute(
        "INSERT INTO tickets (user_id, body, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, body.strip()[:2000], OPEN, now, now),
    )
    return int(cursor.lastrowid)


def get(ticket_id: int) -> Optional[sqlite3.Row]:
    return db.query_one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))


def for_user(user_id: int, limit: int = 5, offset: int = 0) -> list[sqlite3.Row]:
    return db.query(
        "SELECT * FROM tickets WHERE user_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
        (user_id, limit, offset),
    )


def count_for_user(user_id: int) -> int:
    row = db.query_one("SELECT COUNT(*) AS n FROM tickets WHERE user_id = ?", (user_id,))
    return int(row["n"]) if row else 0


def open_tickets(limit: int = 10, offset: int = 0) -> list[sqlite3.Row]:
    return db.query(
        "SELECT * FROM tickets WHERE status != ? ORDER BY id DESC LIMIT ? OFFSET ?",
        (CLOSED, limit, offset),
    )


def count_open() -> int:
    row = db.query_one("SELECT COUNT(*) AS n FROM tickets WHERE status = ?", (OPEN,))
    return int(row["n"]) if row else 0


def reply(ticket_id: int, body: str) -> Optional[sqlite3.Row]:
    db.execute(
        "UPDATE tickets SET reply = ?, status = ?, updated_at = ? WHERE id = ?",
        (body.strip()[:2000], ANSWERED, db.now(), ticket_id),
    )
    return get(ticket_id)


def close(ticket_id: int) -> None:
    db.execute(
        "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
        (CLOSED, db.now(), ticket_id),
    )
