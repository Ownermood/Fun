"""Screen builders: each returns (text, markup) for one view.

Handlers stay thin because every screen can be rebuilt from its identifiers
alone -- which is also what makes Back, Home and Refresh land on exactly the
screen the user expects.
"""

from __future__ import annotations

import sqlite3

from . import config, keyboards, providers, ui
from .services import catalog, orders as orders_service, support as support_service, users

DIVIDER = "──────────────"


def money(amount: int) -> str:
    return f"{amount} {config.CURRENCY}" if amount else "free"


# --------------------------------------------------------------------------
# home / help
# --------------------------------------------------------------------------

def home(user: sqlite3.Row) -> tuple[str, object]:
    active = len(orders_service.active(user["id"]))
    open_tickets = support_service.count_open() if config.is_admin(user["id"]) else 0

    lines = [
        f"👋 <b>Hey {ui.escape(users.display_name(user))}</b>",
        "",
        "Virtual numbers, three taps away.",
        DIVIDER,
        f"👤  Balance     <b>{money(user['balance'])}</b>",
        f"📦  Orders      <b>{orders_service.count(user['id'])}</b>"
        + (f"  ·  {active} active" if active else ""),
        DIVIDER,
        "Pick a button below to start.",
    ]
    return "\n".join(lines), keyboards.home(user["id"], active, open_tickets)


def help_screen() -> tuple[str, object]:
    text = "\n".join(
        [
            "❓ <b>How it works</b>",
            DIVIDER,
            "<b>1.</b>  Tap <b>📱 Get a number</b>",
            "<b>2.</b>  Pick a country, then the service you are registering for",
            "<b>3.</b>  Confirm — the number is yours and the price is deducted",
            "<b>4.</b>  Enter it on the site, then tap <b>📨 Check for SMS</b>",
            "",
            "<b>Good to know</b>",
            f"•  An unused order auto-expires after "
            f"{config.ORDER_TTL_SECONDS // 60} minutes and is refunded in full.",
            "•  Cancel any time before the code arrives for a full refund.",
            "•  These are shared, public numbers — never use them for anything "
            "you care about keeping, and never for accounts holding money or "
            "personal data.",
            DIVIDER,
            "<b>Commands</b>",
            "/start — open the dashboard",
            "/number — jump straight to the catalogue",
            "/orders — your order history",
            "/balance — your account",
            "/support — contact us",
            "/help — this screen",
        ]
    )
    return text, keyboards.back_home()


# --------------------------------------------------------------------------
# catalogue
# --------------------------------------------------------------------------

def countries(page: int) -> tuple[str, object]:
    items = catalog.countries()
    if not items:
        text = "\n".join(
            [
                "🌍 <b>Countries</b>",
                DIVIDER,
                "No countries are online at the moment.",
                "",
                "This is the provider, not you — try <b>🔄 Refresh stock</b> "
                "in a minute.",
            ]
        )
        return text, keyboards.countries([], page)

    _, page, total_pages = keyboards.page_slice(
        items, page, keyboards.COUNTRIES_PER_PAGE
    )
    stock = sum(c.count for c in items)
    text = "\n".join(
        [
            "🌍 <b>Choose a country</b>",
            DIVIDER,
            f"{len(items)} countries online  ·  {stock} numbers in stock",
            f"Page {page} of {total_pages}",
            "",
            "The number beside each country is how many lines are live there.",
        ]
    )
    return text, keyboards.countries(items, page)


def services(country_code: str) -> tuple[str, object]:
    country = catalog.find_country(country_code)
    if country is None:
        return (
            "⚠️ <b>That country just went offline.</b>\n\n"
            "Pick another one — stock changes minute to minute.",
            keyboards.back_home("nav:catalog:1"),
        )

    rows = [
        {
            "code": service.code,
            "label": service.label,
            "price": catalog.price_of(service.code),
        }
        for service in catalog.services(country_code)
    ]
    text = "\n".join(
        [
            f"{country.flag} <b>{ui.escape(country.name)}</b>",
            DIVIDER,
            f"📦  {country.count} numbers in stock",
            "",
            "<b>What are you registering for?</b>",
            "Prices are shown on each button.",
        ]
    )
    return text, keyboards.services(country_code, rows)


def confirm(country_code: str, service_code: str, balance: int) -> tuple[str, object]:
    country = catalog.find_country(country_code)
    service = catalog.find_service(service_code)
    if country is None or service is None:
        return (
            "⚠️ <b>That option is no longer available.</b>",
            keyboards.back_home("nav:catalog:1"),
        )

    price = catalog.price_of(service_code)
    affordable = balance >= price
    lines = [
        "🧾 <b>Confirm your order</b>",
        DIVIDER,
        f"🌍  Country      <b>{country.flag} {ui.escape(country.name)}</b>",
        f"📲  Service      <b>{ui.escape(service.name)}</b>",
        f"💰  Price        <b>{money(price)}</b>",
        f"👤  Balance      <b>{money(balance)}</b>",
        DIVIDER,
    ]
    if affordable:
        lines.append(
            f"The number is held for {config.ORDER_TTL_SECONDS // 60} minutes. "
            "Cancel before the code arrives and you get every credit back."
        )
        if price:
            lines.append(f"Balance after this order: <b>{money(balance - price)}</b>")
    else:
        lines.append(
            f"⚠️ You need <b>{money(price - balance)}</b> more to place this order."
        )
    return "\n".join(lines), keyboards.confirm_order(country_code, service_code, affordable)


def prices() -> tuple[str, object]:
    rows = catalog.service_rows()
    lines = ["💰 <b>Price list</b>", DIVIDER]
    for row in rows:
        state = "" if row["enabled"] else "   <i>(unavailable)</i>"
        lines.append(f"{row['label']}  —  <b>{money(row['price'])}</b>{state}")
    lines += [
        DIVIDER,
        "Every price is charged once, at the moment you confirm an order, "
        "and refunded in full if the order is cancelled or expires unused.",
    ]
    return "\n".join(lines), keyboards.back_home()


# --------------------------------------------------------------------------
# orders
# --------------------------------------------------------------------------

def order_card(order: sqlite3.Row, back: str = "nav:orders:1",
               note: str = "") -> tuple[str, object]:
    status = order["status"]
    pretty = providers.pretty_number(order["number"])

    lines = [
        f"{orders_service.icon(status)} <b>Order #{order['id']}</b>",
        DIVIDER,
        f"📱  <code>+{order['number']}</code>",
        f"      <i>{ui.escape(pretty)}</i>",
        "",
        f"🌍  Country      {ui.escape(order['country_name'])}",
        f"📲  Service      {ui.escape(order['service'].title())}",
        f"💰  Paid         {money(order['price'])}",
        f"📊  Status       <b>{status.title()}</b>",
    ]

    if status == orders_service.ACTIVE:
        lines.append(f"⏳  Expires in   <b>{ui.countdown(order['expires_at'])}</b>")
    else:
        lines.append(f"🕒  Updated      {ui.ago(order['updated_at'])}")

    lines += [
        DIVIDER,
        "Tap the number above to copy it, then "
        "<b>📨 Check for SMS</b> once you have requested the code.",
    ]
    if note:
        lines += ["", note]
    return "\n".join(lines), keyboards.order_card(order, back)


def order_list(user_id: int, page: int) -> tuple[str, object]:
    orders_service.expire_due()
    total = orders_service.count(user_id)

    if total == 0:
        text = "\n".join(
            [
                "📦 <b>My orders</b>",
                DIVIDER,
                "Nothing here yet.",
                "",
                "Tap <b>📱 Get a new number</b> and your first order shows up here.",
            ]
        )
        return text, keyboards.order_list([], 1, 0)

    total_pages = max(1, -(-total // keyboards.LIST_PER_PAGE))
    page = max(1, min(page, total_pages))
    rows = orders_service.history(
        user_id, keyboards.LIST_PER_PAGE, (page - 1) * keyboards.LIST_PER_PAGE
    )
    active = len(orders_service.active(user_id))

    lines = [
        "📦 <b>My orders</b>",
        DIVIDER,
        f"{total} total  ·  {active} active  ·  page {page} of {total_pages}",
        "",
    ]
    for order in rows:
        lines.append(
            f"{orders_service.icon(order['status'])} <b>#{order['id']}</b>  "
            f"<code>+{order['number']}</code>"
        )
        lines.append(
            f"      {ui.escape(order['country_name'])} · "
            f"{ui.escape(order['service'].title())} · {ui.ago(order['created_at'])}"
        )
    lines += [DIVIDER, "Tap an order to open it."]
    return "\n".join(lines), keyboards.order_list(rows, page, total)


def messages(order: sqlite3.Row, inbox, back: str) -> tuple[str, object]:
    lines = [
        f"📨 <b>Inbox · order #{order['id']}</b>",
        DIVIDER,
        f"📱 <code>+{order['number']}</code>",
        "",
    ]
    if not inbox:
        lines += [
            "No messages yet.",
            "",
            "Codes usually land within a minute. Request it on the site, "
            "then tap <b>📨 Check for SMS</b> again.",
        ]
    else:
        for message in inbox:
            lines.append(f"🕒 <i>{ui.escape(message.when)}</i>")
            lines.append(f"<code>{ui.escape(message.text)}</code>")
            lines.append("")
        lines.append(DIVIDER)
        lines.append("Showing the newest messages first.")
    return "\n".join(lines), keyboards.order_card(order, back)


# --------------------------------------------------------------------------
# wallet
# --------------------------------------------------------------------------

def wallet(user: sqlite3.Row) -> tuple[str, object]:
    own = users.transactions(user["id"], limit=3)
    lines = [
        "👤 <b>Your account</b>",
        DIVIDER,
        f"💰  Balance      <b>{money(user['balance'])}</b>",
        f"📦  Orders       <b>{orders_service.count(user['id'])}</b>",
        f"🆔  User ID      <code>{user['id']}</code>",
        f"📅  Joined       {ui.ago(user['created_at'])}",
    ]
    if own:
        lines += [DIVIDER, "<b>Recent activity</b>"]
        for txn in own:
            sign = "+" if txn["amount"] > 0 else "−"
            lines.append(
                f"{sign}{abs(txn['amount'])} {config.CURRENCY}  ·  "
                f"{ui.escape(txn['note'] or txn['kind'])}  ·  {ui.ago(txn['created_at'])}"
            )
    return "\n".join(lines), keyboards.wallet()


def transactions(user_id: int, page: int) -> tuple[str, object]:
    total = len(users.transactions(user_id, limit=10_000))
    total_pages = max(1, -(-total // keyboards.LIST_PER_PAGE))
    page = max(1, min(page, total_pages))
    rows = users.transactions(
        user_id, keyboards.LIST_PER_PAGE, (page - 1) * keyboards.LIST_PER_PAGE
    )

    lines = ["🧾 <b>Transactions</b>", DIVIDER]
    if not rows:
        lines.append("Nothing recorded yet.")
    else:
        lines.append(f"Page {page} of {total_pages}")
        lines.append("")
        for txn in rows:
            sign = "➕" if txn["amount"] > 0 else "➖"
            lines.append(
                f"{sign} <b>{abs(txn['amount'])} {config.CURRENCY}</b>  ·  "
                f"{ui.escape(txn['kind'])}"
            )
            lines.append(
                f"      {ui.escape(txn['note'] or '—')}  ·  {ui.ago(txn['created_at'])}"
            )
    return "\n".join(lines), keyboards.txn_list(page, total)


def topup(user: sqlite3.Row) -> tuple[str, object]:
    lines = [
        "💳 <b>Top up</b>",
        DIVIDER,
        f"Current balance: <b>{money(user['balance'])}</b>",
        "",
        "Top-ups are approved by an operator. Open a request below with the "
        "amount you want and how you would like to pay, and you will get a "
        "reply in this chat.",
        "",
        f"Quote your user ID: <code>{user['id']}</code>",
    ]
    return "\n".join(lines), keyboards.topup()


# --------------------------------------------------------------------------
# support
# --------------------------------------------------------------------------

def support(user_id: int, page: int) -> tuple[str, object]:
    total = support_service.count_for_user(user_id)
    total_pages = max(1, -(-total // keyboards.LIST_PER_PAGE))
    page = max(1, min(page, total_pages))
    rows = support_service.for_user(
        user_id, keyboards.LIST_PER_PAGE, (page - 1) * keyboards.LIST_PER_PAGE
    )

    lines = ["🎫 <b>Support</b>", DIVIDER]
    if not rows:
        lines += [
            "You have no tickets.",
            "",
            "Tap <b>✍️ New ticket</b> and describe the problem — include the "
            "order number if there is one.",
        ]
    else:
        lines.append(f"{total} ticket(s)  ·  page {page} of {total_pages}")
        lines.append("")
        for ticket in rows:
            lines.append(
                f"{support_service.ICONS.get(ticket['status'], '•')} "
                f"<b>#{ticket['id']}</b>  ·  {ticket['status']}  ·  "
                f"{ui.ago(ticket['created_at'])}"
            )
    return "\n".join(lines), keyboards.support(rows, page, total)


def ticket(ticket_row: sqlite3.Row, page: int, admin: bool = False) -> tuple[str, object]:
    lines = [
        f"{support_service.ICONS.get(ticket_row['status'], '•')} "
        f"<b>Ticket #{ticket_row['id']}</b>",
        DIVIDER,
        f"📊  Status   <b>{ticket_row['status'].title()}</b>",
        f"🕒  Opened   {ui.ago(ticket_row['created_at'])}",
    ]
    if admin:
        lines.append(f"🆔  User     <code>{ticket_row['user_id']}</code>")
    lines += ["", "<b>Message</b>", ui.escape(ticket_row["body"])]
    if ticket_row["reply"]:
        lines += ["", "<b>Reply from support</b>", ui.escape(ticket_row["reply"])]

    if admin:
        return "\n".join(lines), keyboards.admin_ticket(ticket_row["id"], page)
    return "\n".join(lines), keyboards.back_home(f"nav:support:{page}")
