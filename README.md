# Mal Crypto Buy Zones

Live spot buy-zone watchlist. Prices from Crypto.com, refreshed every 30 seconds in the browser.

Educational content, not financial advice.

## TWP Terminal

The TWP Terminal (Bitcoin risk model, cycles, on-chain, a watchlist scanner, US macro, alerts and DCA / position-size tools) now lives on the website for Pro and Community members: https://www.tradingwealthproject.com/terminal.html. `terminal.html` here only redirects there. Keep `data/`, `scripts/` and both Actions: the terminal on the website reads its data from this repo.

- **Data.** `data/` is rebuilt daily by the *Terminal data* Action (`scripts/build_data.py`): price history (Coin Metrics), US macro (FRED) and on-chain (BGeometrics free plan, 10 requests a day). Live prices come from Crypto.com in the browser.
- **Alerts.** The *Terminal alerts* Action (`scripts/alerts.py`) runs every 30 minutes and writes `data/alerts.json`, shown in the Alerts tab. To also post alerts to Telegram, add repository secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
