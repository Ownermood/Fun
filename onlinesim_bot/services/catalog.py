"""Catalogue: countries, services, stock and pricing.

Pricing lives in the `pricing` table and is editable from the admin panel.
A service with no row falls back to DEFAULT_PRICE; a disabled service is
hidden from the catalogue but keeps its price for historical orders.
"""

from __future__ import annotations

from .. import db, providers
from ..providers import Country, ProviderError, Service

DEFAULT_PRICE_KEY = "default_price"
DEFAULT_PRICE = 0


def default_price() -> int:
    raw = db.get_setting(DEFAULT_PRICE_KEY, str(DEFAULT_PRICE))
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_PRICE


def set_default_price(price: int) -> None:
    db.set_setting(DEFAULT_PRICE_KEY, str(max(0, int(price))))


def price_of(service: str) -> int:
    row = db.query_one("SELECT price FROM pricing WHERE service = ?", (service,))
    return int(row["price"]) if row else default_price()


def set_price(service: str, price: int) -> None:
    db.execute(
        "INSERT INTO pricing (service, price, enabled, updated_at) VALUES (?, ?, 1, ?) "
        "ON CONFLICT(service) DO UPDATE SET price = excluded.price, "
        "updated_at = excluded.updated_at",
        (service, max(0, int(price)), db.now()),
    )


def is_enabled(service: str) -> bool:
    row = db.query_one("SELECT enabled FROM pricing WHERE service = ?", (service,))
    return bool(row["enabled"]) if row else True


def set_enabled(service: str, enabled: bool) -> None:
    db.execute(
        "INSERT INTO pricing (service, price, enabled, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(service) DO UPDATE SET enabled = excluded.enabled, "
        "updated_at = excluded.updated_at",
        (service, default_price(), int(enabled), db.now()),
    )


def toggle(service: str) -> bool:
    new_state = not is_enabled(service)
    set_enabled(service, new_state)
    return new_state


def countries() -> list[Country]:
    """Online countries, or an empty list when the provider is unhappy."""
    try:
        return providers.default().countries()
    except ProviderError:
        return []


def find_country(code: str) -> Country | None:
    for item in countries():
        if item.code == code:
            return item
    return None


def services(country: str, include_disabled: bool = False) -> list[Service]:
    all_services = providers.default().services(country)
    if include_disabled:
        return all_services
    return [s for s in all_services if is_enabled(s.code)]


def find_service(code: str) -> Service | None:
    for item in providers.default().services(""):
        if item.code == code:
            return item
    return None


def service_rows() -> list[dict]:
    """Every service with its current price and state, for the admin panel."""
    rows = []
    for service in providers.default().services(""):
        rows.append(
            {
                "code": service.code,
                "label": service.label,
                "price": price_of(service.code),
                "enabled": is_enabled(service.code),
            }
        )
    return rows
