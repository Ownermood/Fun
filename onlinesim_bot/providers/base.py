"""Provider abstraction.

A provider knows how to list countries, list the services offered for a
country, hand out a number, and read the SMS inbox for that number.
Everything above this layer (catalogue, pricing, orders) is provider-agnostic,
so a paid API can be dropped in beside the free one without touching handlers.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class ProviderError(RuntimeError):
    """Provider is unreachable or answered with something unusable."""


class OutOfStock(ProviderError):
    """No number available for the requested country/service right now."""


@dataclass(frozen=True)
class Country:
    code: str          # provider-side identifier, e.g. "england"
    name: str          # display name, e.g. "England"
    flag: str = ""     # emoji flag, best effort
    count: int = 0     # numbers currently online

    @property
    def label(self) -> str:
        return f"{self.flag} {self.name}".strip()


@dataclass(frozen=True)
class Service:
    code: str          # e.g. "telegram"
    name: str          # e.g. "Telegram"
    icon: str = "📲"

    @property
    def label(self) -> str:
        return f"{self.icon} {self.name}".strip()


@dataclass(frozen=True)
class Number:
    number: str                       # digits only, no leading +
    country: str
    country_name: str
    updated: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def pretty(self) -> str:
        return f"+{self.number}"


@dataclass(frozen=True)
class Message:
    when: str
    text: str


class Provider:
    """Interface every provider implements."""

    key: str = "base"
    name: str = "Base"
    #: True when numbers are free and pricing is informational only.
    free: bool = False

    def countries(self) -> list[Country]:
        raise NotImplementedError

    def services(self, country: str) -> list[Service]:
        raise NotImplementedError

    def acquire(self, country: str, service: str) -> Number:
        """Return a usable number, or raise OutOfStock."""
        raise NotImplementedError

    def inbox(self, country: str, number: str) -> list[Message]:
        raise NotImplementedError
