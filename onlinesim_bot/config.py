"""Configuration, loaded from environment with sane defaults."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int_set(name: str) -> frozenset[int]:
    raw = _env(name)
    out = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.lstrip("-").isdigit():
            out.add(int(chunk))
    return frozenset(out)


def get_token() -> str:
    """Bot token from BOT_TOKEN, falling back to the legacy token file."""
    token = _env("BOT_TOKEN")
    if token:
        return token

    legacy = BASE_DIR / "token.txt"
    if legacy.exists():
        token = legacy.read_text(encoding="utf-8").strip()
        if token:
            return token

    raise SystemExit(
        "No bot token configured.\n"
        "Set BOT_TOKEN=<token from @BotFather>, "
        f"or write it into {legacy}"
    )


#: Telegram user IDs allowed into the admin panel.
ADMIN_IDS: frozenset[int] = _env_int_set("ADMIN_IDS")

#: Where the SQLite database lives.
DB_PATH: Path = Path(_env("DB_PATH") or (BASE_DIR / "data" / "bot.db"))

#: Currency label shown next to balances and prices.
CURRENCY: str = _env("CURRENCY", "credits")

#: Credits granted to a brand-new user, so the bot is usable out of the box.
SIGNUP_BONUS: int = int(_env("SIGNUP_BONUS", "0") or 0)

#: Support contact shown in the help/ticket screens.
SUPPORT_CONTACT: str = _env("SUPPORT_CONTACT", "")

#: Seconds an order stays open waiting for an SMS before it auto-expires.
ORDER_TTL_SECONDS: int = int(_env("ORDER_TTL_SECONDS", "900") or 900)

#: HTTP timeout for provider calls.
HTTP_TIMEOUT: float = float(_env("HTTP_TIMEOUT", "15") or 15)

#: Minimum seconds between two edits of the same progress message.
EDIT_THROTTLE: float = float(_env("EDIT_THROTTLE", "1.2") or 1.2)


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS
