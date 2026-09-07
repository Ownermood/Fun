"""User records and the balance ledger."""

from __future__ import annotations

import sqlite3
from typing import Optional

from .. import config, db


class InsufficientFunds(RuntimeError):
    def __init__(self, needed: int, have: int) -> None:
        super().__init__(f"Needs {needed}, has {have}")
        self.needed = needed
        self.have = have


class Banned(RuntimeError):
    pass


def touch(tg_user) -> sqlite3.Row:
    """Insert or refresh the user row for an incoming Telegram user."""
    now = db.now()
    db.execute(
        """
        INSERT INTO users (id, username, first_name, last_name, balance,
                           created_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            username     = excluded.username,
            first_name   = excluded.first_name,
            last_name    = excluded.last_name,
            last_seen_at = excluded.last_seen_at
        """,
        (
            tg_user.id,
            tg_user.username,
            tg_user.first_name,
            tg_user.last_name,
            config.SIGNUP_BONUS,
            now,
            now,
        ),
    )

    user = get(tg_user.id)
    assert user is not None

    # Record the signup bonus once, the first time we see the account.
    if config.SIGNUP_BONUS and user["created_at"] == now:
        db.execute(
            "INSERT INTO transactions (user_id, amount, kind, note, created_at) "
            "VALUES (?, ?, 'bonus', 'Welcome bonus', ?)",
            (tg_user.id, config.SIGNUP_BONUS, now),
        )
    return user


def get(user_id: int) -> Optional[sqlite3.Row]:
    return db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))


def display_name(user: sqlite3.Row) -> str:
    return str(
        user["first_name"] or user["last_name"] or user["username"] or user["id"]
    )


def balance(user_id: int) -> int:
    row = db.query_one("SELECT balance FROM users WHERE id = ?", (user_id,))
    return int(row["balance"]) if row else 0


def credit(user_id: int, amount: int, kind: str, note: str = "",
           order_id: int | None = None) -> int:
    """Add credits (amount > 0) and return the new balance."""
    if amount <= 0:
        raise ValueError("credit() expects a positive amount")
    db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, user_id))
    db.execute(
        "INSERT INTO transactions (user_id, amount, kind, note, order_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, amount, kind, note, order_id, db.now()),
    )
    return balance(user_id)


def debit(user_id: int, amount: int, kind: str, note: str = "",
          order_id: int | None = None) -> int:
    """Take credits, refusing to go negative. Returns the new balance."""
    if amount < 0:
        raise ValueError("debit() expects a non-negative amount")
    if amount == 0:
        return balance(user_id)

    # Conditional update is the guard: two concurrent debits cannot both win.
    cursor = db.execute(
        "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
        (amount, user_id, amount),
    )
    if cursor.rowcount == 0:
        raise InsufficientFunds(amount, balance(user_id))

    db.execute(
        "INSERT INTO transactions (user_id, amount, kind, note, order_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, -amount, kind, note, order_id, db.now()),
    )
    return balance(user_id)


def transactions(user_id: int, limit: int = 10, offset: int = 0):
    return db.query(
        "SELECT * FROM transactions WHERE user_id = ? "
        "ORDER BY id DESC LIMIT ? OFFSET ?",
        (user_id, limit, offset),
    )


def set_banned(user_id: int, banned: bool) -> None:
    db.execute("UPDATE users SET is_banned = ? WHERE id = ?", (int(banned), user_id))


def is_banned(user_id: int) -> bool:
    row = db.query_one("SELECT is_banned FROM users WHERE id = ?", (user_id,))
    return bool(row and row["is_banned"])


def stats() -> dict:
    row = db.query_one(
        "SELECT COUNT(*) AS total, COALESCE(SUM(balance), 0) AS credits, "
        "COALESCE(SUM(is_banned), 0) AS banned FROM users"
    )
    day = db.query_one(
        "SELECT COUNT(*) AS n FROM users WHERE last_seen_at > ?", (db.now() - 86400,)
    )
    return {
        "users": int(row["total"]),
        "credits": int(row["credits"]),
        "banned": int(row["banned"]),
        "active_24h": int(day["n"]),
    }
