"""Every keyboard in the bot.

Layout rules kept consistent everywhere, so the bot feels like one surface:
  * the primary action is always the first, full-width button;
  * lists paginate with a single ‹ n/N › row that never moves;
  * every screen except Home ends with a Back / Home row in the same place.
"""

from __future__ import annotations

from math import ceil

from telebot.types import (
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as Markup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from . import config
from .services import orders as orders_service

NOOP = "noop"
COUNTRIES_PER_PAGE = 8
LIST_PER_PAGE = 5

BACK = "⬅️ Back"
HOME = "🏠 Home"


def _nav(back: str, home: str = "nav:home") -> list[Btn]:
    return [Btn(BACK, callback_data=back), Btn(HOME, callback_data=home)]


def pager(prefix: str, page: int, total_pages: int) -> list[Btn]:
    """A ‹ 2/7 › row. Edge buttons become inert rather than disappearing,
    so the row below never shifts under the user's thumb."""
    if total_pages <= 1:
        return []
    prev_page = page - 1 if page > 1 else None
    next_page = page + 1 if page < total_pages else None
    return [
        Btn("‹" if prev_page else "·",
            callback_data=f"{prefix}{prev_page}" if prev_page else NOOP),
        Btn(f"{page}/{total_pages}", callback_data=NOOP),
        Btn("›" if next_page else "·",
            callback_data=f"{prefix}{next_page}" if next_page else NOOP),
    ]


def page_slice(items: list, page: int, per_page: int) -> tuple[list, int, int]:
    """Clamp `page` into range and return (rows, page, total_pages)."""
    total_pages = max(1, ceil(len(items) / per_page))
    page = max(1, min(page, total_pages))
    start = (page - 1) * per_page
    return items[start:start + per_page], page, total_pages


# --------------------------------------------------------------------------
# persistent quick bar
# --------------------------------------------------------------------------

def quick_bar() -> ReplyKeyboardMarkup:
    """Always-visible shortcuts, so nothing needs a remembered command."""
    kb = ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    kb.row(KeyboardButton("📱 Get a number"), KeyboardButton("📦 My orders"))
    kb.row(KeyboardButton("👤 Account"), KeyboardButton("🎫 Support"))
    return kb


# --------------------------------------------------------------------------
# home
# --------------------------------------------------------------------------

def home(user_id: int, active_orders: int = 0, open_tickets: int = 0) -> Markup:
    kb = Markup(row_width=2)
    kb.add(Btn("📱  Get a number", callback_data="nav:catalog"))

    orders_label = "📦  My orders"
    if active_orders:
        orders_label += f"  ·  {active_orders} active"
    kb.add(
        Btn(orders_label, callback_data="nav:orders:1"),
        Btn("👤  Account", callback_data="nav:wallet"),
    )
    kb.add(
        Btn("💰  Prices", callback_data="nav:prices"),
        Btn("🎫  Support", callback_data="nav:support:1"),
    )
    kb.add(Btn("❓  How it works", callback_data="nav:help"))

    if config.is_admin(user_id):
        label = "🛠  Admin panel"
        if open_tickets:
            label += f"  ·  {open_tickets} new"
        kb.add(Btn(label, callback_data="adm:home"))
    return kb


def back_home(back: str = "nav:home") -> Markup:
    kb = Markup(row_width=2)
    kb.row(*_nav(back))
    return kb


# --------------------------------------------------------------------------
# catalogue
# --------------------------------------------------------------------------

def countries(items, page: int) -> Markup:
    kb = Markup(row_width=2)
    rows, page, total_pages = page_slice(items, page, COUNTRIES_PER_PAGE)

    buttons = [
        Btn(f"{c.label}  ·  {c.count}" if c.count else c.label,
            callback_data=f"cat:country:{c.code}")
        for c in rows
    ]
    for index in range(0, len(buttons), 2):
        kb.row(*buttons[index:index + 2])

    pager_row = pager("nav:catalog:", page, total_pages)
    if pager_row:
        kb.row(*pager_row)

    kb.row(Btn("🔄  Refresh stock", callback_data=f"cat:refresh:{page}"))
    kb.row(*_nav("nav:home"))
    return kb


def services(country_code: str, rows: list[dict]) -> Markup:
    """rows: [{code, label, price, stock}]"""
    kb = Markup(row_width=2)
    buttons = [
        Btn(f"{row['label']}  ·  {row['price']}", callback_data=f"cat:svc:{country_code}:{row['code']}")
        if row["price"]
        else Btn(f"{row['label']}  ·  free", callback_data=f"cat:svc:{country_code}:{row['code']}")
        for row in rows
    ]
    for index in range(0, len(buttons), 2):
        kb.row(*buttons[index:index + 2])
    kb.row(*_nav("nav:catalog:1"))
    return kb


def confirm_order(country_code: str, service_code: str, affordable: bool) -> Markup:
    kb = Markup(row_width=1)
    if affordable:
        kb.add(Btn("✅  Confirm & get number",
                   callback_data=f"cat:buy:{country_code}:{service_code}"))
    else:
        kb.add(Btn("💳  Top up balance", callback_data="nav:topup"))
    kb.row(*_nav(f"cat:country:{country_code}"))
    return kb


# --------------------------------------------------------------------------
# orders
# --------------------------------------------------------------------------

def order_card(order, back: str = "nav:orders:1") -> Markup:
    kb = Markup(row_width=2)
    order_id = order["id"]
    is_open = order["status"] == orders_service.ACTIVE

    if is_open:
        kb.add(Btn("📨  Check for SMS", callback_data=f"ord:sms:{order_id}"))
        kb.row(
            Btn("🔄  Another number", callback_data=f"ord:renew:{order_id}"),
            Btn("⛔️  Cancel & refund", callback_data=f"ord:cancel:{order_id}"),
        )
    else:
        kb.add(Btn("📨  View messages", callback_data=f"ord:sms:{order_id}"))
        kb.add(Btn("🔄  Order again", callback_data=f"ord:renew:{order_id}"))

    kb.add(Btn("👤  Open in Telegram", url=f"tg://resolve?phone=+{order['number']}"))
    kb.add(Btn("📋  Copy number", callback_data=f"ord:copy:{order_id}"))
    kb.row(*_nav(back))
    return kb


def order_list(rows, page: int, total: int) -> Markup:
    kb = Markup(row_width=1)
    for order in rows:
        kb.add(
            Btn(
                f"{orders_service.icon(order['status'])}  #{order['id']}  "
                f"+{order['number']}  ·  {order['country_name']}",
                callback_data=f"ord:view:{order['id']}:{page}",
            )
        )

    total_pages = max(1, ceil(total / LIST_PER_PAGE))
    pager_row = pager("nav:orders:", page, total_pages)
    if pager_row:
        kb.row(*pager_row)

    kb.add(Btn("📱  Get a new number", callback_data="nav:catalog"))
    kb.row(*_nav("nav:home"))
    return kb


# --------------------------------------------------------------------------
# wallet & support
# --------------------------------------------------------------------------

def wallet() -> Markup:
    kb = Markup(row_width=2)
    kb.add(Btn("💳  Top up balance", callback_data="nav:topup"))
    kb.add(
        Btn("🧾  Transactions", callback_data="nav:txns:1"),
        Btn("📦  My orders", callback_data="nav:orders:1"),
    )
    kb.row(*_nav("nav:home"))
    return kb


def topup() -> Markup:
    kb = Markup(row_width=1)
    kb.add(Btn("🎫  Request a top-up", callback_data="sup:new:topup"))
    if config.SUPPORT_CONTACT:
        kb.add(Btn("💬  Message support", url=_contact_url(config.SUPPORT_CONTACT)))
    kb.row(*_nav("nav:wallet"))
    return kb


def _contact_url(contact: str) -> str:
    contact = contact.strip()
    if contact.startswith("http"):
        return contact
    return f"https://t.me/{contact.lstrip('@')}"


def support(rows, page: int, total: int) -> Markup:
    kb = Markup(row_width=1)
    kb.add(Btn("✍️  New ticket", callback_data="sup:new:general"))
    for ticket in rows:
        preview = ticket["body"][:28].replace("\n", " ")
        kb.add(
            Btn(f"{_ticket_icon(ticket['status'])}  #{ticket['id']}  {preview}",
                callback_data=f"sup:view:{ticket['id']}:{page}")
        )

    total_pages = max(1, ceil(total / LIST_PER_PAGE))
    pager_row = pager("nav:support:", page, total_pages)
    if pager_row:
        kb.row(*pager_row)

    if config.SUPPORT_CONTACT:
        kb.add(Btn("💬  Message support", url=_contact_url(config.SUPPORT_CONTACT)))
    kb.row(*_nav("nav:home"))
    return kb


def _ticket_icon(status: str) -> str:
    from .services import support as support_service

    return support_service.ICONS.get(status, "•")


def cancel_input(back: str) -> Markup:
    kb = Markup(row_width=1)
    kb.add(Btn("✖️  Cancel", callback_data=back))
    return kb


def txn_list(page: int, total: int) -> Markup:
    kb = Markup(row_width=1)
    total_pages = max(1, ceil(total / LIST_PER_PAGE))
    pager_row = pager("nav:txns:", page, total_pages)
    if pager_row:
        kb.row(*pager_row)
    kb.row(*_nav("nav:wallet"))
    return kb


# --------------------------------------------------------------------------
# admin
# --------------------------------------------------------------------------

def admin_home(open_tickets: int = 0) -> Markup:
    kb = Markup(row_width=2)
    kb.add(Btn("📊  Statistics", callback_data="adm:stats"))
    kb.row(
        Btn("💰  Pricing", callback_data="adm:pricing"),
        Btn("📦  Stock", callback_data="adm:stock"),
    )
    kb.row(
        Btn("👥  Users", callback_data="adm:users"),
        Btn(f"🎫  Tickets{f'  ·  {open_tickets}' if open_tickets else ''}",
            callback_data="adm:tickets:1"),
    )
    kb.add(Btn("💳  Adjust a balance", callback_data="adm:credit"))
    kb.add(Btn("📢  Broadcast", callback_data="adm:broadcast"))
    kb.row(*_nav("nav:home"))
    return kb


def admin_pricing(rows: list[dict]) -> Markup:
    kb = Markup(row_width=2)
    for row in rows:
        kb.row(
            Btn(f"{row['label']}  ·  {row['price']}",
                callback_data=f"adm:price:{row['code']}"),
            Btn("🟢" if row["enabled"] else "🔴",
                callback_data=f"adm:toggle:{row['code']}"),
        )
    kb.add(Btn("🏷  Set default price", callback_data="adm:price:__default__"))
    kb.row(*_nav("adm:home"))
    return kb


def admin_tickets(rows, page: int, total: int) -> Markup:
    kb = Markup(row_width=1)
    for ticket in rows:
        preview = ticket["body"][:28].replace("\n", " ")
        kb.add(
            Btn(f"{_ticket_icon(ticket['status'])}  #{ticket['id']}  {preview}",
                callback_data=f"adm:ticket:{ticket['id']}:{page}")
        )
    total_pages = max(1, ceil(total / LIST_PER_PAGE))
    pager_row = pager("adm:tickets:", page, total_pages)
    if pager_row:
        kb.row(*pager_row)
    kb.row(*_nav("adm:home"))
    return kb


def admin_ticket(ticket_id: int, page: int) -> Markup:
    kb = Markup(row_width=2)
    kb.row(
        Btn("💬  Reply", callback_data=f"adm:treply:{ticket_id}"),
        Btn("✅  Close", callback_data=f"adm:tclose:{ticket_id}"),
    )
    kb.row(*_nav(f"adm:tickets:{page}"))
    return kb


def admin_confirm(action: str, label: str = "✅  Confirm",
                  back: str = "adm:home") -> Markup:
    kb = Markup(row_width=2)
    kb.row(Btn(label, callback_data=action), Btn("✖️  Cancel", callback_data=back))
    return kb
