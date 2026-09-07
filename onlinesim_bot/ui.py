"""Rendering helpers.

Everything the user sees is one message that gets edited in place, so
navigation never leaves a trail of dead screens in the chat. `render` is the
single entry point; it swallows the "message is not modified" noise Telegram
returns when a screen redraws identically.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from telebot.apihelper import ApiTelegramException

from . import config

log = logging.getLogger(__name__)

_last_edit: dict[int, float] = {}
_edit_lock = threading.Lock()


def throttle(chat_id: int) -> None:
    """Space out edits to the same chat so Telegram never 429s us."""
    with _edit_lock:
        previous = _last_edit.get(chat_id, 0.0)
        wait = config.EDIT_THROTTLE - (time.time() - previous)
        if wait > 0:
            time.sleep(wait)
        _last_edit[chat_id] = time.time()


def render(bot, chat_id: int, message_id: int | None, text: str,
           markup: Any = None, *, throttled: bool = False) -> Any:
    """Edit `message_id` in place, or send a fresh message when it is None."""
    if throttled:
        throttle(chat_id)

    if message_id is None:
        return bot.send_message(
            chat_id, text, reply_markup=markup,
            parse_mode="HTML", disable_web_page_preview=True,
        )

    try:
        return bot.edit_message_text(
            chat_id=chat_id, message_id=message_id, text=text,
            reply_markup=markup, parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except ApiTelegramException as exc:
        if "message is not modified" in str(exc):
            return None
        if "message to edit not found" in str(exc) or "message can't be edited" in str(exc):
            return bot.send_message(
                chat_id, text, reply_markup=markup,
                parse_mode="HTML", disable_web_page_preview=True,
            )
        raise


def toast(bot, call, text: str, alert: bool = False) -> None:
    """Answer a callback query; never let its failure break the handler."""
    try:
        bot.answer_callback_query(call.id, text=text[:200], show_alert=alert)
    except ApiTelegramException as exc:
        log.debug("answer_callback_query failed: %s", exc)


def escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def progress_bar(done: int, total: int, width: int = 10) -> str:
    if total <= 0:
        return "▱" * width
    filled = max(0, min(width, round(width * done / total)))
    return "▰" * filled + "▱" * (width - filled)


def ago(timestamp: int) -> str:
    """Compact relative time: 4m, 3h, 2d."""
    delta = max(0, int(time.time()) - int(timestamp))
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


def countdown(until: int) -> str:
    remaining = int(until) - int(time.time())
    if remaining <= 0:
        return "expired"
    if remaining < 60:
        return f"{remaining}s"
    return f"{remaining // 60}m {remaining % 60:02d}s"
