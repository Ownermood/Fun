"""OnlineSim free-numbers provider.

Wraps https://onlinesim.io/api/v1/free_numbers_content/. Every response is
validated before use: the upstream API answers with response != "1" routinely
(country went offline between two calls), and that must be an empty result,
never an exception escaping into a handler.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import requests

from .. import config
from .base import Country, Message, Number, OutOfStock, Provider, ProviderError, Service

BASE = "https://onlinesim.io/api/v1/free_numbers_content"

#: Free numbers are shared and receive whatever arrives, so the service list is
#: a filter over what the inbox actually contains rather than a purchase option.
FREE_SERVICES = [
    Service("any", "Any service", "✳️"),
    Service("telegram", "Telegram", "✈️"),
    Service("whatsapp", "WhatsApp", "🟢"),
    Service("google", "Google", "🔎"),
    Service("facebook", "Facebook", "🔵"),
    Service("instagram", "Instagram", "📸"),
    Service("twitter", "X / Twitter", "✖️"),
    Service("tiktok", "TikTok", "🎵"),
    Service("discord", "Discord", "🎮"),
    Service("microsoft", "Microsoft", "🪟"),
    Service("amazon", "Amazon", "📦"),
    Service("uber", "Uber", "🚗"),
]

_FLAGS: dict[str, str] = {}


def _flag(number: str) -> str:
    """Emoji flag for a number, resolved through phonenumbers when available."""
    if not number:
        return "🌍"
    if number in _FLAGS:
        return _FLAGS[number]

    flag = "🌍"
    try:
        import phonenumbers

        parsed = phonenumbers.parse(f"+{number}")
        region = phonenumbers.region_code_for_country_code(parsed.country_code)
        if region and len(region) == 2 and region.isalpha():
            flag = "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in region.upper())
    except Exception:
        pass

    _FLAGS[number] = flag
    return flag


def pretty_number(number: str) -> str:
    """National-format rendering, falling back to the raw digits."""
    try:
        import phonenumbers

        parsed = phonenumbers.parse(f"+{number}")
        return phonenumbers.format_number(
            parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL
        )
    except Exception:
        return f"+{number}"


class _Cache:
    """Tiny TTL cache so browsing the catalogue does not hammer the API."""

    def __init__(self, ttl: float) -> None:
        self.ttl = ttl
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            hit = self._data.get(key)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        return None

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class OnlineSimProvider(Provider):
    key = "onlinesim"
    name = "OnlineSim (free)"
    free = True

    def __init__(self, ttl: float = 60.0) -> None:
        self._cache = _Cache(ttl)
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "OnlineSimBot/2.0"

    # -- transport ---------------------------------------------------------

    def _get(self, path: str) -> dict:
        url = f"{BASE}{path}"
        try:
            resp = self._session.get(url, timeout=config.HTTP_TIMEOUT)
            resp.raise_for_status()
            payload = resp.json()
        except requests.Timeout as exc:
            raise ProviderError("The number provider timed out.") from exc
        except requests.RequestException as exc:
            raise ProviderError("Could not reach the number provider.") from exc
        except ValueError as exc:
            raise ProviderError("The number provider sent an invalid reply.") from exc

        if not isinstance(payload, dict):
            raise ProviderError("The number provider sent an invalid reply.")
        return payload

    @staticmethod
    def _ok(payload: dict) -> bool:
        return str(payload.get("response", "")) == "1"

    # -- catalogue ---------------------------------------------------------

    def countries(self) -> list[Country]:
        cached = self._cache.get("countries")
        if cached is not None:
            return cached

        payload = self._get("/countries")
        if not self._ok(payload):
            raise ProviderError("The provider has no countries online right now.")

        # The upstream field really is spelled "counties".
        raw = payload.get("counties") or payload.get("countries") or []
        countries: list[Country] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("online"):
                continue
            code = str(item.get("name") or "").strip()
            if not code:
                continue
            countries.append(
                Country(
                    code=code,
                    name=code.replace("_", " ").title(),
                    flag=_flag(str(item.get("number") or "")),
                    count=int(item.get("count") or 0),
                )
            )

        countries.sort(key=lambda c: c.name)
        self._cache.put("countries", countries)
        return countries

    def country(self, code: str) -> Country | None:
        for item in self.countries():
            if item.code == code:
                return item
        return None

    def services(self, country: str) -> list[Service]:
        return list(FREE_SERVICES)

    # -- numbers -----------------------------------------------------------

    def numbers(self, country: str) -> list[Number]:
        key = f"numbers:{country}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        payload = self._get(f"/{country}?lang=en")
        if not self._ok(payload):
            return []

        display = country.replace("_", " ").title()
        numbers: list[Number] = []
        for item in payload.get("numbers") or []:
            if not isinstance(item, dict):
                continue
            digits = str(item.get("full_number") or "").strip().lstrip("+")
            if not digits.isdigit():
                continue
            numbers.append(
                Number(
                    number=digits,
                    country=country,
                    country_name=display,
                    updated=str(item.get("data_humans") or ""),
                )
            )

        self._cache.put(key, numbers)
        return numbers

    def acquire(self, country: str, service: str) -> Number:
        numbers = self.numbers(country)
        if not numbers:
            raise OutOfStock(f"No numbers online for {country.replace('_', ' ').title()}.")

        for candidate in numbers:
            try:
                if self.inbox(country, candidate.number):
                    return candidate
            except ProviderError:
                continue

        # Inbox empty everywhere is still a usable number; hand out the freshest.
        return numbers[0]

    def inbox(self, country: str, number: str) -> list[Message]:
        payload = self._get(f"/{country}/{number}?lang=en")
        if not self._ok(payload) or not payload.get("online"):
            return []

        block = payload.get("messages") or {}
        rows = block.get("data") if isinstance(block, dict) else None
        if not isinstance(rows, list):
            return []

        messages: list[Message] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").split("received from OnlineSIM.io")[0]
            messages.append(Message(when=str(item.get("data_humans") or ""), text=text.strip()))
        return messages

    def invalidate(self) -> None:
        self._cache.clear()
