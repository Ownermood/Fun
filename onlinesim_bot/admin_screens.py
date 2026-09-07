"""Admin panel screens."""

from __future__ import annotations

from . import config, db, keyboards, providers, ui
from .screens import DIVIDER, money
from .services import catalog, orders as orders_service, support as support_service, users


def home() -> tuple[str, object]:
    open_tickets = support_service.count_open()
    user_stats = users.stats()
    order_stats = orders_service.stats()
    lines = [
        "🛠 <b>Admin panel</b>",
        DIVIDER,
        f"👥  Users        <b>{user_stats['users']}</b>  "
        f"({user_stats['active_24h']} active today)",
        f"📦  Orders       <b>{order_stats['total']}</b>  "
        f"({order_stats['today']} today)",
        f"🎫  Open tickets <b>{open_tickets}</b>",
        DIVIDER,
        "Pick a section below.",
    ]
    return "\n".join(lines), keyboards.admin_home(open_tickets)


def stats() -> tuple[str, object]:
    user_stats = users.stats()
    order_stats = orders_service.stats()
    by_status = order_stats["by_status"]

    lines = [
        "📊 <b>Statistics</b>",
        DIVIDER,
        "<b>Users</b>",
        f"  Total          {user_stats['users']}",
        f"  Active 24h     {user_stats['active_24h']}",
        f"  Banned         {user_stats['banned']}",
        f"  Credits held   {user_stats['credits']} {config.CURRENCY}",
        "",
        "<b>Orders</b>",
        f"  Total          {order_stats['total']}",
        f"  Last 24h       {order_stats['today']}",
    ]
    for status in (
        orders_service.ACTIVE,
        orders_service.COMPLETED,
        orders_service.CANCELLED,
        orders_service.EXPIRED,
        orders_service.REFUNDED,
    ):
        lines.append(
            f"  {orders_service.icon(status)} {status.title():<13} "
            f"{by_status.get(status, 0)}"
        )
    lines += [
        "",
        f"<b>Revenue booked</b>   {order_stats['revenue']} {config.CURRENCY}",
        DIVIDER,
        "<b>Provider</b>",
    ]
    for provider in providers.all_providers():
        lines.append(f"  {provider.name}  ·  {'free' if provider.free else 'paid'}")
    return "\n".join(lines), keyboards.back_home("adm:home")


def pricing() -> tuple[str, object]:
    rows = catalog.service_rows()
    lines = [
        "💰 <b>Pricing</b>",
        DIVIDER,
        f"Default price for anything unset: <b>{money(catalog.default_price())}</b>",
        "",
        "Tap a service to change its price, or the 🟢/🔴 dot to take it "
        "off sale. Disabled services stay hidden from the catalogue but keep "
        "their price on past orders.",
    ]
    return "\n".join(lines), keyboards.admin_pricing(rows)


def stock() -> tuple[str, object]:
    countries = catalog.countries()
    lines = ["📦 <b>Live stock</b>", DIVIDER]
    if not countries:
        lines += [
            "The provider is reporting nothing online.",
            "",
            "That is upstream, not a bot fault — the catalogue will refill "
            "itself when numbers come back.",
        ]
    else:
        total = sum(c.count for c in countries)
        lines.append(f"{len(countries)} countries  ·  {total} numbers online")
        lines.append("")
        for country in sorted(countries, key=lambda c: -c.count)[:20]:
            lines.append(f"{country.flag} {country.name:<18} {country.count}")
        if len(countries) > 20:
            lines.append(f"…and {len(countries) - 20} more")
    return "\n".join(lines), keyboards.back_home("adm:home")


def user_overview() -> tuple[str, object]:
    rows = db.query(
        "SELECT u.*, (SELECT COUNT(*) FROM orders o WHERE o.user_id = u.id) AS orders "
        "FROM users u ORDER BY u.last_seen_at DESC LIMIT 15"
    )
    lines = ["👥 <b>Users</b>", DIVIDER, "Most recently active first.", ""]
    for row in rows:
        flag = "🚫 " if row["is_banned"] else ""
        handle = f"@{row['username']}" if row["username"] else users.display_name(row)
        lines.append(
            f"{flag}<code>{row['id']}</code>  {ui.escape(handle)}"
        )
        lines.append(
            f"      {row['balance']} {config.CURRENCY}  ·  {row['orders']} orders  "
            f"·  {ui.ago(row['last_seen_at'])}"
        )
    lines += [
        DIVIDER,
        "Use <b>💳 Adjust a balance</b> to credit or debit an account by ID.",
    ]
    return "\n".join(lines), keyboards.back_home("adm:home")


def tickets(page: int) -> tuple[str, object]:
    row = db.query_one("SELECT COUNT(*) AS n FROM tickets WHERE status != ?",
                       (support_service.CLOSED,))
    total = int(row["n"]) if row else 0
    total_pages = max(1, -(-total // keyboards.LIST_PER_PAGE))
    page = max(1, min(page, total_pages))
    rows = support_service.open_tickets(
        keyboards.LIST_PER_PAGE, (page - 1) * keyboards.LIST_PER_PAGE
    )

    lines = ["🎫 <b>Tickets</b>", DIVIDER]
    if not rows:
        lines.append("No open tickets. 🎉")
    else:
        lines.append(f"{total} open  ·  page {page} of {total_pages}")
        lines.append("")
        for ticket in rows:
            lines.append(
                f"{support_service.ICONS.get(ticket['status'], '•')} "
                f"<b>#{ticket['id']}</b>  from <code>{ticket['user_id']}</code>  ·  "
                f"{ui.ago(ticket['created_at'])}"
            )
    return "\n".join(lines), keyboards.admin_tickets(rows, page, total)


def ask(title: str, body: str, back: str) -> tuple[str, object]:
    text = "\n".join([title, DIVIDER, body])
    return text, keyboards.cancel_input(back)
