"""Order lifecycle: create -> active -> completed / expired / cancelled.

Money moves at exactly two points: debited on create, refunded once on
cancel or expiry. `refunded` is a terminal marker so a double refund is
impossible even if two callbacks race.
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from .. import config, db, providers
from ..providers import Message, OutOfStock, ProviderError
from . import catalog, users

ACTIVE = "active"
COMPLETED = "completed"
CANCELLED = "cancelled"
EXPIRED = "expired"
REFUNDED = "refunded"

OPEN_STATUSES = (ACTIVE,)
STATUS_ICONS = {
    ACTIVE: "🟡",
    COMPLETED: "✅",
    CANCELLED: "⛔️",
    EXPIRED: "⌛️",
    REFUNDED: "↩️",
}


class OrderError(RuntimeError):
    pass


def icon(status: str) -> str:
    return STATUS_ICONS.get(status, "•")


def create(user_id: int, country_code: str, service_code: str) -> sqlite3.Row:
    """Reserve a number and charge for it. Refunds itself if anything fails."""
    country = catalog.find_country(country_code)
    if country is None:
        raise OrderError("That country just went offline. Pick another one.")

    service = catalog.find_service(service_code)
    if service is None:
        raise OrderError("Unknown service.")
    if not catalog.is_enabled(service_code):
        raise OrderError(f"{service.name} is temporarily unavailable.")

    price = catalog.price_of(service_code)
    provider = providers.default()

    # Charge first so two parallel orders cannot overdraw the balance.
    users.debit(user_id, price, "order", f"{service.name} · {country.name}")

    try:
        number = provider.acquire(country_code, service_code)
    except (OutOfStock, ProviderError) as exc:
        if price:
            users.credit(user_id, price, "refund", "Order could not be filled")
        raise OrderError(str(exc)) from exc

    now = db.now()
    cursor = db.execute(
        """
        INSERT INTO orders (user_id, provider, country, country_name, service,
                            number, price, status, created_at, updated_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            provider.key,
            country_code,
            country.name,
            service_code,
            number.number,
            price,
            ACTIVE,
            now,
            now,
            now + config.ORDER_TTL_SECONDS,
        ),
    )
    order_id = int(cursor.lastrowid)

    if price:
        db.execute(
            "UPDATE transactions SET order_id = ? WHERE id = "
            "(SELECT MAX(id) FROM transactions WHERE user_id = ? AND kind = 'order')",
            (order_id, user_id),
        )

    order = get(order_id)
    assert order is not None
    return order


def get(order_id: int) -> Optional[sqlite3.Row]:
    return db.query_one("SELECT * FROM orders WHERE id = ?", (order_id,))


def owned(order_id: int, user_id: int) -> Optional[sqlite3.Row]:
    return db.query_one(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)
    )


def history(user_id: int, limit: int = 5, offset: int = 0) -> list[sqlite3.Row]:
    return db.query(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
        (user_id, limit, offset),
    )


def count(user_id: int) -> int:
    row = db.query_one("SELECT COUNT(*) AS n FROM orders WHERE user_id = ?", (user_id,))
    return int(row["n"]) if row else 0


def active(user_id: int) -> list[sqlite3.Row]:
    expire_due()
    return db.query(
        "SELECT * FROM orders WHERE user_id = ? AND status = ? ORDER BY id DESC",
        (user_id, ACTIVE),
    )


def _set_status(order_id: int, status: str, code: str | None = None) -> None:
    db.execute(
        "UPDATE orders SET status = ?, updated_at = ?, code = COALESCE(?, code) "
        "WHERE id = ?",
        (status, db.now(), code, order_id),
    )


def inbox(order: sqlite3.Row, limit: int = 5) -> list[Message]:
    """Read the SMS inbox, marking the order complete on the first message."""
    provider = providers.get(order["provider"])
    messages = provider.inbox(order["country"], order["number"])[:limit]
    if messages and order["status"] == ACTIVE:
        _set_status(order["id"], COMPLETED, messages[0].text[:200])
    return messages


def cancel(order_id: int, user_id: int) -> sqlite3.Row:
    """Cancel an active order and refund it exactly once."""
    cursor = db.execute(
        "UPDATE orders SET status = ?, updated_at = ? "
        "WHERE id = ? AND user_id = ? AND status = ?",
        (CANCELLED, db.now(), order_id, user_id, ACTIVE),
    )
    if cursor.rowcount == 0:
        raise OrderError("That order is no longer active.")

    order = get(order_id)
    assert order is not None
    if order["price"]:
        users.credit(user_id, order["price"], "refund", f"Order #{order_id} cancelled",
                     order_id)
        _set_status(order_id, REFUNDED)
        order = get(order_id)
    return order


def expire_due() -> int:
    """Expire and refund every order past its TTL. Returns how many."""
    due = db.query(
        "SELECT * FROM orders WHERE status = ? AND expires_at <= ?",
        (ACTIVE, db.now()),
    )
    for order in due:
        cursor = db.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
            (EXPIRED, db.now(), order["id"], ACTIVE),
        )
        if cursor.rowcount and order["price"]:
            users.credit(
                order["user_id"], order["price"], "refund",
                f"Order #{order['id']} expired", order["id"],
            )
            _set_status(order["id"], REFUNDED)
    return len(due)


def stats() -> dict:
    rows = db.query("SELECT status, COUNT(*) AS n FROM orders GROUP BY status")
    by_status = {row["status"]: int(row["n"]) for row in rows}
    revenue = db.query_one(
        "SELECT COALESCE(SUM(price), 0) AS total FROM orders WHERE status IN (?, ?)",
        (ACTIVE, COMPLETED),
    )
    today = db.query_one(
        "SELECT COUNT(*) AS n FROM orders WHERE created_at > ?", (db.now() - 86400,)
    )
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "revenue": int(revenue["total"]),
        "today": int(today["n"]),
    }
