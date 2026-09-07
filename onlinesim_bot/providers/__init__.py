"""Provider registry."""

from __future__ import annotations

from .base import (
    Country,
    Message,
    Number,
    OutOfStock,
    Provider,
    ProviderError,
    Service,
)
from .onlinesim import OnlineSimProvider, pretty_number

_PROVIDERS: dict[str, Provider] = {}


def register(provider: Provider) -> Provider:
    _PROVIDERS[provider.key] = provider
    return provider


def get(key: str) -> Provider:
    if key not in _PROVIDERS:
        raise ProviderError(f"Unknown provider: {key}")
    return _PROVIDERS[key]


def default() -> Provider:
    return get("onlinesim")


def all_providers() -> list[Provider]:
    return list(_PROVIDERS.values())


register(OnlineSimProvider())

__all__ = [
    "Country",
    "Message",
    "Number",
    "OutOfStock",
    "Provider",
    "ProviderError",
    "Service",
    "all_providers",
    "default",
    "get",
    "pretty_number",
    "register",
]
