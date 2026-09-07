"""End-to-end smoke test: no network, no Telegram."""
import os, pathlib, sys, tempfile, types

ROOT = str(pathlib.Path(__file__).resolve().parents[2])
tmp = tempfile.mkdtemp()
os.environ.update(
    BOT_TOKEN="1:TEST", ADMIN_IDS="42",
    DB_PATH=os.path.join(tmp, "t.db"), CURRENCY="credits",
    SIGNUP_BONUS="100", ORDER_TTL_SECONDS="900", EDIT_THROTTLE="0",
)
sys.path.append(ROOT)

from onlinesim_bot import db, providers, keyboards, screens, admin_screens, states
from onlinesim_bot.providers.base import Country, Message, Number, Provider, OutOfStock
from onlinesim_bot.services import catalog, orders, support, users

class Stub(Provider):
    key, name, free = "onlinesim", "Stub", True
    def __init__(self): self.empty = False
    def countries(self):
        return [Country("england","England","🏴",5), Country("united_states","United States","🇺🇸",3)]
    def services(self, c):
        from onlinesim_bot.providers.onlinesim import FREE_SERVICES
        return list(FREE_SERVICES)
    def acquire(self, c, s):
        if self.empty: raise OutOfStock("nothing online")
        return Number("447700900123", c, c.replace("_"," ").title(), "1m ago")
    def inbox(self, c, n):
        return [Message("just now", "Your code is 55123")] if not self.empty else []

stub = Stub()
providers.register(stub)
db.init()

class U:  # fake telegram user
    def __init__(self, i, n): self.id, self.first_name, self.last_name, self.username = i, n, None, n.lower()

alice = users.touch(U(1001, "Alice"))
admin = users.touch(U(42, "Admin"))
assert alice["balance"] == 100, alice["balance"]
print("✓ signup bonus applied")

# pricing
catalog.set_default_price(5)
catalog.set_price("telegram", 25)
assert catalog.price_of("telegram") == 25
assert catalog.price_of("google") == 5
assert catalog.toggle("whatsapp") is False
assert [s.code for s in catalog.services("england")].count("whatsapp") == 0
print("✓ pricing + enable/disable")

# order lifecycle
o = orders.create(1001, "england", "telegram")
assert o["status"] == "active" and users.balance(1001) == 75
print(f"✓ order #{o['id']} created, charged 25, balance {users.balance(1001)}")

msgs = orders.inbox(o)
assert msgs and orders.get(o["id"])["status"] == "completed"
print("✓ sms received -> completed")

# refund path
o2 = orders.create(1001, "england", "telegram")
assert users.balance(1001) == 50
o2 = orders.cancel(o2["id"], 1001)
assert o2["status"] == "refunded" and users.balance(1001) == 75
try:
    orders.cancel(o2["id"], 1001); raise AssertionError("double refund!")
except orders.OrderError: pass
print("✓ cancel refunds once, double-cancel refused")

# expiry
o3 = orders.create(1001, "england", "telegram")
db.execute("UPDATE orders SET expires_at = ? WHERE id = ?", (db.now()-1, o3["id"]))
assert orders.expire_due() == 1 and users.balance(1001) == 75
print("✓ expiry auto-refunds")

# out of stock -> refund, no order
stub.empty = True
before = users.balance(1001)
try:
    orders.create(1001, "england", "telegram"); raise AssertionError("should fail")
except orders.OrderError: pass
assert users.balance(1001) == before
stub.empty = False
print("✓ failed order refunds fully")

# insufficient funds
try:
    users.debit(1001, 10**6, "order"); raise AssertionError("overdraft!")
except users.InsufficientFunds: pass
assert users.balance(1001) == 75
print("✓ overdraft refused")

# tickets
tid = support.open_ticket(1001, "where is my code")
support.reply(tid, "check again in a minute")
assert support.get(tid)["status"] == "answered"
support.close(tid); assert support.get(tid)["status"] == "closed"
print("✓ ticket open/reply/close")

# every screen renders, every callback_data is a legal length + routes
def walk(built, name):
    text, markup = built
    assert text and len(text) < 4096, f"{name}: bad text len {len(text)}"
    datas = []
    if markup and getattr(markup, "keyboard", None):
        for row in markup.keyboard:
            for btn in row:
                d = getattr(btn, "callback_data", None)
                if d:
                    assert len(d.encode()) <= 64, f"{name}: callback too long: {d}"
                    datas.append(d)
    return datas

alice = users.get(1001)
seen = set()
for name, built in [
    ("home", screens.home(alice)),
    ("help", screens.help_screen()),
    ("countries", screens.countries(1)),
    ("countries p9", screens.countries(9)),
    ("services", screens.services("england")),
    ("services bad", screens.services("atlantis")),
    ("confirm", screens.confirm("england", "telegram", 75)),
    ("confirm poor", screens.confirm("england", "telegram", 0)),
    ("prices", screens.prices()),
    ("orders", screens.order_list(1001, 1)),
    ("orders empty", screens.order_list(999, 1)),
    ("card", screens.order_card(orders.get(o["id"]))),
    ("messages", screens.messages(orders.get(o["id"]), msgs, "nav:orders:1")),
    ("messages empty", screens.messages(orders.get(o["id"]), [], "nav:orders:1")),
    ("wallet", screens.wallet(alice)),
    ("txns", screens.transactions(1001, 1)),
    ("topup", screens.topup(alice)),
    ("support", screens.support(1001, 1)),
    ("ticket", screens.ticket(support.get(tid), 1)),
    ("adm home", admin_screens.home()),
    ("adm stats", admin_screens.stats()),
    ("adm pricing", admin_screens.pricing()),
    ("adm stock", admin_screens.stock()),
    ("adm users", admin_screens.user_overview()),
    ("adm tickets", admin_screens.tickets(1)),
]:
    seen.update(walk(built, name))
print(f"✓ {len(seen)} distinct callbacks across 25 screens, all within Telegram limits")

# every callback namespace is claimed by the router
KNOWN = {"nav", "cat", "ord", "sup", "adm", "noop"}
for d in seen:
    ns = d.split(":")[0]
    assert ns in KNOWN, f"unrouted callback namespace: {d}"
print("✓ no unrouted buttons")

# provider hardening against junk responses
from onlinesim_bot.providers.onlinesim import OnlineSimProvider
real = OnlineSimProvider()
real._get = lambda path: {"response": "0"}
assert real.numbers("england") == [] and real.inbox("england", "1") == []
real._get = lambda path: {"response": "1", "numbers": [{"full_number": None}, "junk"], "online": True, "messages": None}
assert real.numbers("england") == [] and real.inbox("england", "1") == []
print("✓ provider survives malformed upstream payloads")

# stats
print("✓ stats:", users.stats(), orders.stats()["by_status"])
print("\nALL CHECKS PASSED")
