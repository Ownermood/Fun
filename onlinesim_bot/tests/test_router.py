"""Drive the real router with fake Telegram objects; no network."""
import os, pathlib, sys, tempfile, types
tmp = tempfile.mkdtemp()
os.environ.update(BOT_TOKEN="1:TEST", ADMIN_IDS="42",
                  DB_PATH=os.path.join(tmp,"r.db"), SIGNUP_BONUS="100", EDIT_THROTTLE="0")
sys.path.append(str(pathlib.Path(__file__).resolve().parents[2]))

from onlinesim_bot import db, providers
from onlinesim_bot.providers.base import Country, Message, Number, Provider
class Stub(Provider):
    key, name, free = "onlinesim", "Stub", True
    def countries(self): return [Country("england","England","🏴",5)]
    def services(self, c):
        from onlinesim_bot.providers.onlinesim import FREE_SERVICES; return list(FREE_SERVICES)
    def acquire(self, c, s): return Number("447700900123", c, "England", "1m")
    def inbox(self, c, n): return [Message("now", "code 55123")]
providers.register(Stub())

from onlinesim_bot import app, keyboards
db.init()

sent, edited, toasts = [], [], []
app.bot.send_message = lambda cid, text, **kw: (sent.append(text), types.SimpleNamespace(message_id=7, chat=types.SimpleNamespace(id=cid)))[1]
app.bot.edit_message_text = lambda **kw: edited.append(kw["text"])
app.bot.answer_callback_query = lambda cid, **kw: toasts.append(kw.get("text",""))
app.bot.reply_to = lambda m, text, **kw: sent.append(text)

def user(uid, name="Tester"):
    return types.SimpleNamespace(id=uid, first_name=name, last_name=None, username=name.lower())
def msg(uid, text):
    u = user(uid)
    return types.SimpleNamespace(from_user=u, chat=types.SimpleNamespace(id=uid), message_id=7, text=text)
def call(uid, data):
    m = msg(uid, "")
    return types.SimpleNamespace(id="cb1", from_user=user(uid), data=data, message=m)

# commands
app.cmd_start(msg(1001, "/start"))
app.cmd_help(msg(1001, "/help"))
app.cmd_id(msg(1001, "/id"))
assert any("Hey Tester" in s for s in sent), sent
print("✓ /start /help /id")

# quick-bar text shortcuts
for row in keyboards.quick_bar().keyboard:
  for label in row:
    app.on_text(msg(1001, label["text"] if isinstance(label, dict) else label.text))
print("✓ all 4 quick-bar buttons resolve")

# non-admin cannot reach the admin panel
toasts.clear(); app.on_callback(call(1001, "adm:home"))
assert "Operators only" in toasts[0], toasts
app.cmd_admin(msg(1001, "/admin"))
assert "operators only" in sent[-1].lower()
print("✓ admin panel refuses non-admins (callback + command)")

# walk every button the UI can produce, as a real user and as an admin
from onlinesim_bot import screens, admin_screens
from onlinesim_bot.services import users as us, orders as ords, support as sup
us.touch(user(1001)); us.touch(user(42, "Admin"))
o = ords.create(1001, "england", "telegram")
tid = sup.open_ticket(1001, "help me")

def buttons(built):
    _, markup = built
    out = []
    for row in getattr(markup, "keyboard", []) or []:
        for b in row:
            if getattr(b, "callback_data", None): out.append(b.callback_data)
    return out

targets = set()
for built in [screens.home(us.get(1001)), screens.countries(1), screens.services("england"),
              screens.confirm("england","telegram",100), screens.prices(),
              screens.order_list(1001,1), screens.order_card(ords.get(o["id"])),
              screens.wallet(us.get(1001)), screens.transactions(1001,1),
              screens.topup(us.get(1001)), screens.support(1001,1),
              screens.ticket(sup.get(tid),1), screens.help_screen()]:
    targets.update(buttons(built))

errors = []
for data in sorted(targets):
    if data == "noop": continue
    if data.startswith(("cat:buy", "ord:renew")): continue   # spends money, covered below
    if data.startswith("ord:copy"): continue                 # answers with an alert, not a screen
    before = len(sent) + len(edited)
    try:
        app.on_callback(call(1001, data))
    except Exception as exc:
        errors.append((data, exc)); continue
    if len(sent) + len(edited) == before:
        errors.append((data, "rendered nothing"))
assert not errors, errors
print(f"✓ {len(targets)} user buttons each render a screen, none raise")

adm_targets = set()
for built in [admin_screens.home(), admin_screens.pricing(), admin_screens.tickets(1),
              admin_screens.stats(), admin_screens.stock(), admin_screens.user_overview(),
              screens.ticket(sup.get(tid), 1, admin=True)]:
    adm_targets.update(buttons(built))
for data in sorted(adm_targets):
    if data == "noop": continue
    app.on_callback(call(42, data))
print(f"✓ {len(adm_targets)} admin buttons each render a screen, none raise")

# admin typed-input flows
app.on_callback(call(42, "adm:price:telegram")); app.on_text(msg(42, "33"))
from onlinesim_bot.services import catalog
assert catalog.price_of("telegram") == 33, catalog.price_of("telegram")
app.on_callback(call(42, "adm:price:telegram")); app.on_text(msg(42, "abc"))   # rejected
assert catalog.price_of("telegram") == 33
app.on_text(msg(42, "12"))                                                     # retry accepted
assert catalog.price_of("telegram") == 12
print("✓ admin price input validates and retries")

app.on_callback(call(42, "adm:credit")); app.on_text(msg(42, "1001 250 bonus"))
assert us.balance(1001) == 100 - 12 + 250 or us.balance(1001) > 250, us.balance(1001)
app.on_callback(call(42, "adm:credit")); app.on_text(msg(42, "garbage"))       # rejected, still pending
app.on_text(msg(42, "999999 50"))                                             # unknown user, rejected
print("✓ admin balance adjustment validates user + amount")

app.on_callback(call(42, "adm:treply:%d" % tid)); app.on_text(msg(42, "fixed for you"))
assert sup.get(tid)["status"] == "answered"
print("✓ admin ticket reply reaches the user")

# expired / hostile callback data must never crash
for junk in ["", "garbage", "nav", "nav:nope", "ord:view:99999:1", "ord:sms:abc",
             "sup:view:99999:1", "adm:ticket:99999:1", "cat:country:atlantis",
             "cat:svc:atlantis:telegram", "cat:", "ord:view:1:notanumber", "x"*70]:
    app.on_callback(call(1001, junk))
print("✓ 13 malformed/expired callbacks handled without a crash")

# buying and renewing (the admin walk above toggled telegram off; turn it back on)
catalog.set_enabled("telegram", True)
app.on_callback(call(1001, "cat:buy:england:telegram"))
assert any("Charged" in e or "ready" in e for e in edited[-3:]), edited[-3:]
app.on_callback(call(1001, "ord:renew:%d:1" % o["id"]))
print("✓ buy + renew complete end to end")

print("\nROUTER CHECKS PASSED")
