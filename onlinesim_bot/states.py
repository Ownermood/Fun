"""Pending free-text input, keyed by chat.

The bot is button-first; the only time it wants typed input is a ticket body,
a price, a credit adjustment or a broadcast. A pending entry says what the
next plain message in that chat means, and where to return afterwards.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional

_lock = threading.Lock()
_pending: dict[int, "Pending"] = {}


@dataclass
class Pending:
    kind: str                 # what we are collecting
    back: str                 # callback to return to on cancel
    message_id: Optional[int] = None   # screen to redraw
    payload: str = ""         # extra context, e.g. a service code


def expect(chat_id: int, pending: Pending) -> None:
    with _lock:
        _pending[chat_id] = pending


def take(chat_id: int) -> Optional[Pending]:
    """Pop the pending request, if any."""
    with _lock:
        return _pending.pop(chat_id, None)


def peek(chat_id: int) -> Optional[Pending]:
    with _lock:
        return _pending.get(chat_id)


def clear(chat_id: int) -> None:
    with _lock:
        _pending.pop(chat_id, None)
