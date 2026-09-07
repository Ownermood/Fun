"""Telegram wiring: commands, the callback router, and free-text input."""

from __future__ import annotations

import functools
import logging
import threading
import time

import telebot
from telebot.apihelper import ApiTelegramException

from . import admin_screens, config, db, keyboards, providers, screens, states, ui
from .providers import ProviderError
from .services import (
    catalog,
    orders as orders_service,
    support as support_service,
    users,
)
from .services.orders import OrderError
from .services.users import InsufficientFunds
from .states import Pending

log = logging.getLogger(__name__)

bot = telebot.TeleBot(config.get_token(), parse_mode="HTML", threaded=True)


# --------------------------------------------------------------------------
# plumbing
# --------------------------------------------------------------------------

def _chat_of(event) -> tuple[int, int | None]:
    """(chat_id, message_id) for either a Message or a CallbackQuery."""
    message = getattr(event, "message", None) or event
    return message.chat.id, getattr(message, "message_id", None)


def _fail(event, note: str) -> None:
    """Show a dead-end-free error screen: always a way back Home."""
    chat_id, message_id = _chat_of(event)
    text = "\n".join(
        [
            "⚠️ <b>Something went wrong</b>",
            screens.DIVIDER,
            note,
            "",
            "Nothing was charged. Tap 🏠 Home and try again.",
        ]
    )
    try:
        ui.render(bot, chat_id, message_id, text, keyboards.back_home())
    except ApiTelegramException:
        log.exception("could not deliver the error screen")


def safe(handler):
    """Every handler is wrapped: no traceback ever reaches the user, and no
    exception ever silently swallows a tap."""

    @functools.wraps(handler)
    def wrapper(event, *args, **kwargs):
        try:
            return handler(event, *args, **kwargs)
        except InsufficientFunds as exc:
            _answer(event, f"Not enough balance — you need {exc.needed - exc.have} more.")
        except (OrderError, ProviderError) as exc:
            _answer(event, str(exc), alert=True)
            _fail(event, ui.escape(str(exc)))
        except ApiTelegramException as exc:
            log.warning("telegram api error in %s: %s", handler.__name__, exc)
        except Exception:
            log.exception("unhandled error in %s", handler.__name__)
            _answer(event, "Something broke on our side.")
            _fail(event, "An unexpected error occurred and has been logged.")

    return wrapper


def _answer(event, text: str, alert: bool = False) -> None:
    if hasattr(event, "id") and hasattr(event, "data"):
        ui.toast(bot, event, text, alert)


def _user(event):
    """Resolve (and refresh) the user behind an event, or None if banned."""
    tg_user = event.from_user
    user = users.touch(tg_user)
    if user["is_banned"]:
        return None
    return user


def _show(event, built: tuple[str, object], *, fresh: bool = False) -> None:
    text, markup = built
    chat_id, message_id = _chat_of(event)
    ui.render(bot, chat_id, None if fresh else message_id, text, markup)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

@bot.message_handler(commands=["start", "restart", "menu"])
@safe
def cmd_start(message):
    user = _user(message)
    if user is None:
        return bot.reply_to(message, "🚫 Your account is suspended.")

    states.clear(message.chat.id)
    text, markup = screens.home(user)
    bot.send_message(message.chat.id, text, reply_markup=keyboards.quick_bar())
    ui.render(bot, message.chat.id, None, text, markup)


@bot.message_handler(commands=["help", "usage"])
@safe
def cmd_help(message):
    _user(message)
    _show(message, screens.help_screen(), fresh=True)


@bot.message_handler(commands=["number", "numbers", "catalog", "catalogue"])
@safe
def cmd_number(message):
    _user(message)
    _show(message, screens.countries(1), fresh=True)


@bot.message_handler(commands=["orders", "history"])
@safe
def cmd_orders(message):
    _user(message)
    _show(message, screens.order_list(message.from_user.id, 1), fresh=True)


@bot.message_handler(commands=["balance", "account", "wallet"])
@safe
def cmd_balance(message):
    user = _user(message)
    if user:
        _show(message, screens.wallet(user), fresh=True)


@bot.message_handler(commands=["prices", "price"])
@safe
def cmd_prices(message):
    _user(message)
    _show(message, screens.prices(), fresh=True)


@bot.message_handler(commands=["support", "ticket"])
@safe
def cmd_support(message):
    _user(message)
    _show(message, screens.support(message.from_user.id, 1), fresh=True)


@bot.message_handler(commands=["admin"])
@safe
def cmd_admin(message):
    _user(message)
    if not config.is_admin(message.from_user.id):
        return bot.reply_to(message, "🚫 This command is for operators only.")
    _show(message, admin_screens.home(), fresh=True)


@bot.message_handler(commands=["cancel"])
@safe
def cmd_cancel(message):
    states.clear(message.chat.id)
    bot.reply_to(message, "✖️ Cancelled. Send /start for the dashboard.")


@bot.message_handler(commands=["id", "whoami"])
@safe
def cmd_id(message):
    bot.reply_to(message, f"🆔 Your user ID is <code>{message.from_user.id}</code>")


# --------------------------------------------------------------------------
# free text: quick bar + pending input
# --------------------------------------------------------------------------

QUICK_BAR = {
    "📱 Get a number": lambda m: screens.countries(1),
    "📦 My orders": lambda m: screens.order_list(m.from_user.id, 1),
    "👤 Account": lambda m: screens.wallet(users.touch(m.from_user)),
    "🎫 Support": lambda m: screens.support(m.from_user.id, 1),
}


@bot.message_handler(content_types=["text"])
@safe
def on_text(message):
    user = _user(message)
    if user is None:
        return

    shortcut = QUICK_BAR.get(message.text.strip())
    if shortcut:
        states.clear(message.chat.id)
        return _show(message, shortcut(message), fresh=True)

    pending = states.take(message.chat.id)
    if pending is None:
        return _show(message, screens.home(user), fresh=True)

    _handle_input(message, pending, user)


def _handle_input(message, pending: Pending, user) -> None:
    chat_id = message.chat.id
    body = message.text.strip()

    if pending.kind in ("ticket", "topup"):
        prefix = "Top-up request: " if pending.kind == "topup" else ""
        ticket_id = support_service.open_ticket(user["id"], prefix + body)
        _notify_admins(
            f"🎫 <b>New ticket #{ticket_id}</b>\n"
            f"From <code>{user['id']}</code>\n\n{ui.escape(body[:500])}"
        )
        text, markup = screens.support(user["id"], 1)
        ui.render(
            bot, chat_id, None,
            f"✅ <b>Ticket #{ticket_id} opened.</b>\nWe will reply right here.\n\n"
            + text,
            markup,
        )
        return

    if not config.is_admin(user["id"]):
        return _show(message, screens.home(user), fresh=True)

    if pending.kind == "price":
        if not body.lstrip("-").isdigit() or int(body) < 0:
            states.expect(chat_id, pending)
            return _show(
                message,
                admin_screens.ask("💰 <b>Set price</b>",
                                  "That is not a whole, non-negative number. "
                                  "Send a number like <code>25</code>.",
                                  "adm:pricing"),
                fresh=True,
            )
        price = int(body)
        if pending.payload == "__default__":
            catalog.set_default_price(price)
        else:
            catalog.set_price(pending.payload, price)
        return _show(message, admin_screens.pricing(), fresh=True)

    if pending.kind == "credit":
        parts = body.split()
        if len(parts) < 2 or not parts[0].isdigit() or not _is_int(parts[1]):
            states.expect(chat_id, pending)
            return _show(
                message,
                admin_screens.ask(
                    "💳 <b>Adjust a balance</b>",
                    "Send <code>&lt;user_id&gt; &lt;amount&gt; [note]</code>, "
                    "for example <code>12345678 100 manual top-up</code>. "
                    "A negative amount debits.",
                    "adm:home",
                ),
                fresh=True,
            )

        target_id, amount = int(parts[0]), int(parts[1])
        note = " ".join(parts[2:]) or "Operator adjustment"
        if users.get(target_id) is None:
            states.expect(chat_id, pending)
            return _show(
                message,
                admin_screens.ask("💳 <b>Adjust a balance</b>",
                                  f"No user <code>{target_id}</code> has used the bot yet.",
                                  "adm:home"),
                fresh=True,
            )

        if amount >= 0:
            balance = users.credit(target_id, amount, "admin", note)
        else:
            try:
                balance = users.debit(target_id, -amount, "admin", note)
            except InsufficientFunds as exc:
                states.expect(chat_id, pending)
                return _show(
                    message,
                    admin_screens.ask("💳 <b>Adjust a balance</b>",
                                      f"That user only has {exc.have} {config.CURRENCY}.",
                                      "adm:home"),
                    fresh=True,
                )

        _send_quiet(
            target_id,
            f"💰 <b>Balance updated</b>\n{'+' if amount >= 0 else '−'}"
            f"{abs(amount)} {config.CURRENCY}\n"
            f"{ui.escape(note)}\n\nNew balance: <b>{balance} {config.CURRENCY}</b>",
        )
        text, markup = admin_screens.home()
        return ui.render(
            bot, chat_id, None,
            f"✅ <b>Done.</b> <code>{target_id}</code> now holds "
            f"{balance} {config.CURRENCY}.\n\n" + text,
            markup,
        )

    if pending.kind == "treply":
        ticket = support_service.reply(int(pending.payload), body)
        if ticket:
            _send_quiet(
                ticket["user_id"],
                f"💬 <b>Reply on ticket #{ticket['id']}</b>\n\n{ui.escape(body)}",
            )
        return _show(message, admin_screens.tickets(1), fresh=True)

    if pending.kind == "broadcast":
        sent = _broadcast(body)
        text, markup = admin_screens.home()
        return ui.render(
            bot, chat_id, None,
            f"📢 <b>Broadcast delivered to {sent} user(s).</b>\n\n" + text, markup,
        )


def _is_int(value: str) -> bool:
    return value.lstrip("+-").isdigit()


# --------------------------------------------------------------------------
# callback router
# --------------------------------------------------------------------------

@bot.callback_query_handler(func=lambda call: True)
@safe
def on_callback(call):
    data = call.data or ""
    if data == keyboards.NOOP:
        return ui.toast(bot, call, "")

    user = _user(call)
    if user is None:
        return ui.toast(bot, call, "🚫 Your account is suspended.", alert=True)

    namespace, _, rest = data.partition(":")
    parts = rest.split(":") if rest else []

    handler = {
        "nav": _route_nav,
        "cat": _route_catalog,
        "ord": _route_orders,
        "sup": _route_support,
        "adm": _route_admin,
    }.get(namespace)

    if handler is None:
        return ui.toast(bot, call, "That button has expired — tap 🏠 Home.", alert=True)

    handler(call, user, parts)


def _int_at(parts: list[str], index: int, default: int = 1) -> int:
    try:
        return int(parts[index])
    except (IndexError, ValueError):
        return default


def _route_nav(call, user, parts) -> None:
    section = parts[0] if parts else "home"

    if section == "home":
        states.clear(call.message.chat.id)
        _show(call, screens.home(user))
    elif section == "catalog":
        _show(call, screens.countries(_int_at(parts, 1)))
    elif section == "orders":
        _show(call, screens.order_list(user["id"], _int_at(parts, 1)))
    elif section == "wallet":
        _show(call, screens.wallet(user))
    elif section == "txns":
        _show(call, screens.transactions(user["id"], _int_at(parts, 1)))
    elif section == "topup":
        _show(call, screens.topup(user))
    elif section == "prices":
        _show(call, screens.prices())
    elif section == "support":
        _show(call, screens.support(user["id"], _int_at(parts, 1)))
    elif section == "help":
        _show(call, screens.help_screen())
    else:
        return ui.toast(bot, call, "Unknown screen.")
    ui.toast(bot, call, "")


def _route_catalog(call, user, parts) -> None:
    action = parts[0] if parts else ""

    if action == "country":
        _show(call, screens.services(parts[1]))
        ui.toast(bot, call, "")

    elif action == "refresh":
        provider = providers.default()
        if hasattr(provider, "invalidate"):
            provider.invalidate()
        _show(call, screens.countries(_int_at(parts, 1)))
        ui.toast(bot, call, "🔄 Stock refreshed")

    elif action == "svc":
        _show(call, screens.confirm(parts[1], parts[2], user["balance"]))
        ui.toast(bot, call, "")

    elif action == "buy":
        _place_order(call, user, parts[1], parts[2])

    else:
        ui.toast(bot, call, "Unknown action.")


def _place_order(call, user, country_code: str, service_code: str) -> None:
    chat_id, message_id = _chat_of(call)
    ui.render(
        bot, chat_id, message_id,
        "⏳ <b>Reserving your number…</b>\n\n" + ui.progress_bar(1, 3)
        + "\nchecking stock",
        None,
    )
    ui.toast(bot, call, "Working on it…")

    order = orders_service.create(user["id"], country_code, service_code)
    note = (
        "🎉 <b>Your number is ready.</b>"
        if order["price"] == 0
        else f"🎉 <b>Charged {order['price']} {config.CURRENCY}.</b>"
    )
    _show(call, screens.order_card(order, "nav:orders:1", note))


def _route_orders(call, user, parts) -> None:
    action = parts[0] if parts else ""
    order_id = _int_at(parts, 1, 0)
    order = orders_service.owned(order_id, user["id"])
    if order is None:
        return ui.toast(bot, call, "That order is not yours or no longer exists.",
                        alert=True)

    page = _int_at(parts, 2)
    back = f"nav:orders:{page}"

    if action == "view":
        _show(call, screens.order_card(order, back))
        ui.toast(bot, call, "")

    elif action == "sms":
        ui.toast(bot, call, "📨 Checking the inbox…")
        inbox = orders_service.inbox(order)
        order = orders_service.get(order_id)
        _show(call, screens.messages(order, inbox, back))
        if not inbox:
            ui.toast(bot, call, "No messages yet — give it a minute.", alert=True)

    elif action == "cancel":
        order = orders_service.cancel(order_id, user["id"])
        refund = (
            f"↩️ <b>Refunded {order['price']} {config.CURRENCY}.</b>"
            if order["price"]
            else "⛔️ <b>Order cancelled.</b>"
        )
        _show(call, screens.order_card(order, back, refund))
        ui.toast(bot, call, "Cancelled and refunded.")

    elif action == "renew":
        _place_order(call, user, order["country"], order["service"])

    elif action == "copy":
        ui.toast(bot, call, f"+{order['number']}", alert=True)

    else:
        ui.toast(bot, call, "Unknown action.")


def _route_support(call, user, parts) -> None:
    action = parts[0] if parts else ""
    chat_id, message_id = _chat_of(call)

    if action == "new":
        kind = parts[1] if len(parts) > 1 else "general"
        states.expect(chat_id, Pending(kind="topup" if kind == "topup" else "ticket",
                                       back="nav:support:1", message_id=message_id))
        prompt = (
            "How much would you like to add, and how do you want to pay?"
            if kind == "topup"
            else "Describe the problem in one message. Include the order "
                 "number if there is one."
        )
        _show(call, admin_screens.ask("✍️ <b>New ticket</b>", prompt, "nav:support:1"))
        ui.toast(bot, call, "Send your message as normal text.")

    elif action == "view":
        ticket = support_service.get(_int_at(parts, 1, 0))
        if ticket is None or ticket["user_id"] != user["id"]:
            return ui.toast(bot, call, "That ticket is not yours.", alert=True)
        _show(call, screens.ticket(ticket, _int_at(parts, 2)))
        ui.toast(bot, call, "")

    else:
        ui.toast(bot, call, "Unknown action.")


# --------------------------------------------------------------------------
# admin routes
# --------------------------------------------------------------------------

def _route_admin(call, user, parts) -> None:
    if not config.is_admin(user["id"]):
        return ui.toast(bot, call, "🚫 Operators only.", alert=True)

    action = parts[0] if parts else "home"
    chat_id, message_id = _chat_of(call)

    if action == "home":
        states.clear(chat_id)
        _show(call, admin_screens.home())

    elif action == "stats":
        _show(call, admin_screens.stats())

    elif action == "pricing":
        _show(call, admin_screens.pricing())

    elif action == "stock":
        _show(call, admin_screens.stock())

    elif action == "users":
        _show(call, admin_screens.user_overview())

    elif action == "toggle":
        enabled = catalog.toggle(parts[1])
        _show(call, admin_screens.pricing())
        return ui.toast(bot, call, f"{parts[1]} is now {'on' if enabled else 'off'} sale")

    elif action == "price":
        service = parts[1]
        states.expect(chat_id, Pending("price", "adm:pricing", message_id, service))
        label = "the default price" if service == "__default__" else service
        _show(call, admin_screens.ask(
            "💰 <b>Set price</b>",
            f"Send the new price for <b>{ui.escape(label)}</b> as a whole number "
            f"of {config.CURRENCY}. Send <code>0</code> to make it free.",
            "adm:pricing",
        ))
        return ui.toast(bot, call, "Send the new price.")

    elif action == "credit":
        states.expect(chat_id, Pending("credit", "adm:home", message_id))
        _show(call, admin_screens.ask(
            "💳 <b>Adjust a balance</b>",
            "Send <code>&lt;user_id&gt; &lt;amount&gt; [note]</code>.\n"
            "For example <code>12345678 100 manual top-up</code>.\n"
            "A negative amount debits the account.",
            "adm:home",
        ))
        return ui.toast(bot, call, "Send the adjustment.")

    elif action == "broadcast":
        states.expect(chat_id, Pending("broadcast", "adm:home", message_id))
        _show(call, admin_screens.ask(
            "📢 <b>Broadcast</b>",
            "Send the message to deliver to every user who is not banned. "
            "HTML formatting is allowed.",
            "adm:home",
        ))
        return ui.toast(bot, call, "Send the broadcast text.")

    elif action == "tickets":
        _show(call, admin_screens.tickets(_int_at(parts, 1)))

    elif action == "ticket":
        ticket = support_service.get(_int_at(parts, 1, 0))
        if ticket is None:
            return ui.toast(bot, call, "That ticket is gone.", alert=True)
        _show(call, screens.ticket(ticket, _int_at(parts, 2), admin=True))

    elif action == "treply":
        ticket_id = _int_at(parts, 1, 0)
        states.expect(chat_id, Pending("treply", "adm:tickets:1", message_id,
                                       str(ticket_id)))
        _show(call, admin_screens.ask(
            f"💬 <b>Reply to ticket #{ticket_id}</b>",
            "Send your reply. It is delivered to the user immediately.",
            "adm:tickets:1",
        ))
        return ui.toast(bot, call, "Send your reply.")

    elif action == "tclose":
        support_service.close(_int_at(parts, 1, 0))
        _show(call, admin_screens.tickets(1))
        return ui.toast(bot, call, "Ticket closed.")

    else:
        return ui.toast(bot, call, "Unknown admin action.")

    ui.toast(bot, call, "")


# --------------------------------------------------------------------------
# outbound helpers
# --------------------------------------------------------------------------

def _send_quiet(chat_id: int, text: str, markup=None) -> bool:
    """Send without letting a blocked user break the caller."""
    try:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
        return True
    except ApiTelegramException as exc:
        log.info("could not message %s: %s", chat_id, exc)
        return False


def _notify_admins(text: str) -> None:
    for admin_id in config.ADMIN_IDS:
        _send_quiet(admin_id, text)


def _broadcast(text: str) -> int:
    rows = db.query("SELECT id FROM users WHERE is_banned = 0")
    sent = 0
    for row in rows:
        if _send_quiet(row["id"], text):
            sent += 1
        time.sleep(0.05)          # stay under Telegram's 30 msg/s ceiling
    return sent


# --------------------------------------------------------------------------
# background sweeper
# --------------------------------------------------------------------------

def _sweeper(interval: int = 60) -> None:
    """Expire and refund stale orders even when nobody opens the bot."""
    while True:
        time.sleep(interval)
        try:
            expired = orders_service.expire_due()
            if expired:
                log.info("expired %s stale order(s)", expired)
        except Exception:
            log.exception("sweeper pass failed")


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    db.init()

    me = bot.get_me()
    log.info("running as @%s (id %s)", me.username, me.id)
    if not config.ADMIN_IDS:
        log.warning(
            "ADMIN_IDS is empty — the admin panel is unreachable. "
            "Set ADMIN_IDS to your Telegram user ID (get it with /id)."
        )

    threading.Thread(target=_sweeper, daemon=True, name="sweeper").start()

    try:
        bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
    except KeyboardInterrupt:
        log.info("stopped by user")
