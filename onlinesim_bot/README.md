<div align="center">
  <h2>📱 Virtual Number Bot</h2>
  <p>A button-first Telegram bot for virtual numbers — dashboard, catalogue,
  balances, orders, support and an admin panel.</p>
</div>

---

## What it does

Everything happens in **one message that redraws in place**. There is no
scrollback of dead screens, no command to memorise, and no button that leads
to a dead end — every screen but Home ends with the same `⬅️ Back  🏠 Home`
row, in the same position.

| | |
|---|---|
| 🏠 **Dashboard** | Balance, order count and every section, one tap away |
| 📱 **Catalogue** | Countries with live stock counts, paginated 8 at a time |
| 🌍 **Country → service** | Pick where, then what you are registering for |
| 💰 **Prices** | Shown on the button itself, and on a confirmation screen before anything is charged |
| 💳 **Order flow** | Confirm → number reserved → check for SMS, with a live expiry countdown |
| 📦 **Order history** | Paginated, status-coded, every past number reachable |
| 👤 **Account** | Balance, join date, recent activity, full transaction ledger |
| 🎫 **Support** | Open a ticket, get the reply in the same chat |
| 🔄 **Order status** | Active / completed / cancelled / expired / refunded, each with its own icon |
| 🛠 **Admin panel** | Stats, pricing, stock, users, tickets, balance adjustments, broadcast |

## Install

```bash
pip install -r onlinesim_bot/requirements.txt
```

## Configure

Everything is environment variables — copy `.env.example` and fill it in:

```bash
export BOT_TOKEN="123456789:AA..."   # from @BotFather
export ADMIN_IDS="123456789"         # your Telegram ID; send /id to the bot
```

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | — | **Required.** Falls back to `onlinesim_bot/token.txt` |
| `ADMIN_IDS` | empty | Comma-separated IDs that may open the admin panel |
| `DB_PATH` | `onlinesim_bot/data/bot.db` | SQLite file |
| `CURRENCY` | `credits` | Label shown next to every amount |
| `SIGNUP_BONUS` | `0` | Credits granted on first `/start` |
| `SUPPORT_CONTACT` | empty | `@username` shown as a direct-message button |
| `ORDER_TTL_SECONDS` | `900` | How long a number is held before auto-refund |
| `HTTP_TIMEOUT` | `15` | Provider request timeout |
| `EDIT_THROTTLE` | `1.2` | Minimum seconds between edits to one chat |

Prices start at `0`, so the bot works out of the box as a free-number bot.
Set them from **🛠 Admin panel → 💰 Pricing** whenever you want.

## Run

```bash
python -m onlinesim_bot
```

## Commands

Every one of these is also a button, so nobody has to remember them.

| | |
|---|---|
| `/start` | the dashboard |
| `/number` | jump to the catalogue |
| `/orders` | order history |
| `/balance` | your account |
| `/prices` | price list |
| `/support` | tickets |
| `/help` | how it works |
| `/id` | your Telegram user ID |
| `/admin` | admin panel (operators only) |
| `/cancel` | abandon whatever the bot is waiting for you to type |

## How the money works

There are exactly two points where credits move, and both are in
`services/orders.py`:

* **charged** the moment an order is confirmed — before the provider is even
  called, so two parallel orders can never overdraw a balance;
* **refunded once** on cancel, on expiry, or when the provider cannot fill
  the order. `refunded` is a terminal status, so a double refund is
  impossible even if two taps race.

Every movement is written to the `transactions` ledger with a reason.

A background sweeper expires and refunds stale orders every 60 seconds,
whether or not the user ever reopens the bot.

## Architecture

```
config.py          environment configuration
db.py              SQLite schema + thread-local connections (WAL)
ui.py              in-place rendering, edit throttling, HTML escaping
keyboards.py       every keyboard, one layout language
screens.py         user screens: (text, markup) from identifiers alone
admin_screens.py   admin screens
states.py          what the next typed message in a chat means
app.py             commands, callback router, background sweeper
providers/
  base.py          Provider interface: countries, services, acquire, inbox
  onlinesim.py     OnlineSim free-numbers provider, TTL-cached
services/
  users.py         accounts + balance ledger
  catalog.py       countries, services, pricing, stock
  orders.py        order lifecycle and refunds
  support.py       tickets
```

Screens rebuild themselves from identifiers alone, which is what makes Back,
Home and Refresh always land exactly where the user expects.

### Adding a paid provider

Subclass `providers.base.Provider`, implement four methods, and register it:

```python
from onlinesim_bot import providers

class MyProvider(providers.Provider):
    key, name, free = "myapi", "My API", False
    def countries(self): ...
    def services(self, country): ...
    def acquire(self, country, service): ...   # raise OutOfStock if none
    def inbox(self, country, number): ...

providers.register(MyProvider())
```

Nothing above that layer changes — catalogue, pricing, orders and every
handler are provider-agnostic.

## Error handling

* Every handler is wrapped in `@safe`: no traceback ever reaches a user, and
  no exception silently swallows a tap. Failures render an error screen that
  still has a way Home.
* Every provider response is validated before use — a `response != "1"`, a
  missing key, an HTML error page and a timeout all become an empty result
  or a friendly message, never a crash.
* Expired and malformed `callback_data` answer with "tap 🏠 Home" instead of
  raising.
* Edits are throttled per chat so Telegram never rate-limits the bot.

## Tests

```bash
python onlinesim_bot/tests/test_core.py
python onlinesim_bot/tests/test_router.py
```

No network, no token, throwaway database. See `tests/README.md`.

## A word on the numbers

These are **public, shared** numbers — anyone can read their inbox. They are
for throwaway signups only. Never use one for an account holding money,
personal data, or anything you would mind a stranger reading. The bot says
so on its own help screen too.
