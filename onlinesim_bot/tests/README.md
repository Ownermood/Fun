# Tests

No network, no Telegram, no bot token needed — the provider and the Telegram
transport are both stubbed, and each run uses a throwaway SQLite file.

```bash
python onlinesim_bot/tests/test_core.py     # billing, orders, refunds, screens
python onlinesim_bot/tests/test_router.py   # every button, end to end
```

`test_core.py` covers the money paths (charge, refund-once, overdraft,
expiry) and renders all 25 screens, asserting no `callback_data` exceeds
Telegram's 64-byte limit and no button points at an unrouted namespace.

`test_router.py` drives the real handlers with fake Telegram objects: it
presses all 72 buttons the UI can produce, walks the admin typed-input
flows, and throws 13 malformed or expired callbacks at the router.
