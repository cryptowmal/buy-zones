"""TWP Terminal alerts. Runs every 30 minutes in GitHub Actions.

Checks:
- Bitcoin risk moving into a new band (same model as the terminal)
- Watchlist coins reaching each of their five buy-zone entries
- Fear & Greed hitting extreme fear or extreme greed
- Major coins going RSI-oversold on the daily

Every new alert is added to data/alerts.json (shown in the terminal's Alerts tab).
If TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set as repository secrets, alerts
are also posted to that Telegram channel or group.
"""
import csv, io, json, math, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
FEED, STATE = os.path.join(DATA, "alerts.json"), os.path.join(DATA, "alerts_state.json")
UA = {"User-Agent": "twp-terminal-alerts/1.0"}
CDC = "https://api.crypto.com/exchange/v1/public/"
SHEET = ("https://docs.google.com/spreadsheets/d/16ZyC_ub-WWFwk-dv0nY3otlvwnrMf86Xb5Hun_eFRkY/"
         "gviz/tq?tqx=out:csv&sheet=Watchlist&range=A3:AL300&headers=0")
SITE = "https://cryptowmal.github.io/buy-zones/"
MAJORS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "LINK", "AVAX", "SUI", "LTC"]
RU, RL, RN = (10.807087560594264, -1.1240407705986637), (-3.39413996301907, 0.30083723474629065), 374
GEN = datetime(2009, 1, 3, tzinfo=timezone.utc).timestamp()
BANDS = [(0.2, "Accumulate"), (0.4, "Lean in"), (0.6, "Neutral"), (0.8, "Caution"), (9, "Distribute")]


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode()


def candles(pair, count=300):
    j = json.loads(get(f"{CDC}get-candlestick?instrument_name={pair}&timeframe=1D&count={count}"))
    return sorted(((int(k["t"]), float(k["c"])) for k in j.get("result", {}).get("data", [])), key=lambda x: x[0])


def rsi(c, n=14):
    if len(c) <= n:
        return None
    g = sum(max(c[i] - c[i - 1], 0) for i in range(1, n + 1)) / n
    l = sum(max(c[i - 1] - c[i], 0) for i in range(1, n + 1)) / n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g, l = (g * (n - 1) + max(d, 0)) / n, (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def fmt(v):
    return f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}" if v >= 1 else f"${v:.6g}"


def btc_risk(price):
    h = json.load(open(os.path.join(DATA, "history.json")))["btc"]
    t0 = datetime.fromisoformat(h["start"]).replace(tzinfo=timezone.utc).timestamp()
    closes = {int(t0 // 86400) + i: c for i, c in enumerate(h["c"])}
    for t, c in candles("BTC_USD"):
        closes[t // 86400000] = c
    days = sorted(closes)
    days = list(range(days[0], days[-1] + 1))
    last = None
    series = []
    for d in days:
        last = closes.get(d, last)
        series.append(last)
    series[-1] = price
    sma = sum(series[-RN:]) / RN
    x = math.log((days[-1] * 86400 - GEN) / 86400)
    u, l = RU[0] + RU[1] * x, RL[0] + RL[1] * x
    return (math.log(price / sma) - l) / (u - l)


def band(r):
    return next(name for lim, name in BANDS if r < lim)


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", body, timeout=20).read()
    except Exception as e:
        print("telegram failed:", e, file=sys.stderr)


def main():
    try:
        state = json.load(open(STATE))
    except Exception:
        state = {}
    try:
        feed = json.load(open(FEED))
    except Exception:
        feed = {"alerts": []}
    first_run = not state
    new = []

    def alert(kind, title, body, key, value):
        if state.get(key) == value:
            return
        state[key] = value
        if not first_run:  # the first run only records the starting state
            new.append({"t": int(time.time() * 1000), "kind": kind, "title": title, "body": body})

    tickers = {}
    try:
        for d in json.loads(get(CDC + "get-tickers"))["result"]["data"]:
            try:
                tickers[d["i"].upper()] = float(d["a"])
            except (KeyError, TypeError, ValueError):
                pass
    except Exception as e:
        print("tickers failed:", e, file=sys.stderr)

    # 1. Bitcoin risk band
    if "BTC_USD" in tickers:
        try:
            r = btc_risk(tickers["BTC_USD"])
            b = band(max(0.0, min(1.0, r)))
            alert("risk", f"Bitcoin risk moved into {b}", f"TWP risk is now {max(0, min(1, r)):.2f} with BTC at {fmt(tickers['BTC_USD'])}.", "risk_band", b)
        except Exception as e:
            print("risk failed:", e, file=sys.stderr)

    # 2. Buy-zone entries
    try:
        rows = list(csv.reader(io.StringIO(get(SHEET))))
        hi = next(i for i, x in enumerate(rows) if x and x[0] == "Ticker")
        for x in rows[hi + 1:]:
            if not x or not x[0].strip():
                continue
            t = x[0].strip().upper()
            pair = ((x[37] if len(x) > 37 else "").strip() or t + "_USD").upper()
            try:
                top, bot = float(x[7].replace(",", "").replace("$", "")), float(x[8].replace(",", "").replace("$", ""))
            except (ValueError, IndexError):
                continue
            px = tickers.get(pair)
            if not px:
                continue
            top, bot = max(top, bot), min(top, bot)
            step = (top - bot) / 4
            reached = sum(1 for k in range(5) if px <= top - k * step)
            key = f"zone_{t}"
            prev = state.get(key, 0)
            if reached > prev:
                alert("zone", f"{t} hit buy-zone entry {reached} of 5",
                      f"{t} is at {fmt(px)}. Entry {reached} is {fmt(top - (reached - 1) * step)}; the zone runs {fmt(bot)} to {fmt(top)}.", key, reached)
            elif reached < prev and px > top * 1.03:
                state[key] = 0  # reset once price has clearly left the zone
            elif reached < prev:
                state[key] = reached
    except Exception as e:
        print("zones failed:", e, file=sys.stderr)

    # 3. Fear & Greed extremes
    try:
        fg = json.loads(get("https://api.alternative.me/fng/?limit=1"))["data"][0]
        v = int(fg["value"])
        zone = "extreme fear" if v <= 15 else "extreme greed" if v >= 85 else "normal"
        if zone != "normal":
            alert("sentiment", f"Fear & Greed at {v}: {zone}", "Sentiment extremes have often lined up with local turning points.", "fg_zone", zone)
        else:
            state["fg_zone"] = "normal"
    except Exception as e:
        print("fng failed:", e, file=sys.stderr)

    # 4. RSI oversold majors (daily)
    for t in MAJORS:
        try:
            c = [x[1] for x in candles(t + "_USD", 120)]
            if t + "_USD" in tickers:
                c[-1] = tickers[t + "_USD"]
            v = rsi(c)
            if v is None:
                continue
            key = f"rsi_{t}"
            if v < 30:
                alert("rsi", f"{t} daily RSI oversold ({v:.0f})", f"{t} at {fmt(c[-1])}.", key, "os")
            elif v > 75:
                alert("rsi", f"{t} daily RSI overbought ({v:.0f})", f"{t} at {fmt(c[-1])}.", key, "ob")
            elif 40 < v < 65:
                state[key] = "mid"
        except Exception as e:
            print("rsi", t, "failed:", e, file=sys.stderr)

    for a in new:
        telegram(f"{a['title']}\n{a['body']}\n\nTWP Terminal: {SITE}terminal.html#alerts")
    feed["alerts"] = (new[::-1] + feed.get("alerts", []))[:60]
    feed["checked"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    os.makedirs(DATA, exist_ok=True)
    json.dump(state, open(STATE, "w"), separators=(",", ":"), sort_keys=True)
    if new or first_run or not os.path.exists(FEED):
        json.dump(feed, open(FEED, "w"), separators=(",", ":"))
    print(f"{len(new)} new alerts")


if __name__ == "__main__":
    main()
