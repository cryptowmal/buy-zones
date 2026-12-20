"""Builds the static data files the TWP Terminal reads.

Runs daily in GitHub Actions (see .github/workflows/terminal-data.yml).
- data/history.json : BTC and ETH daily closes (Coin Metrics community data).
  The terminal tops this up in the browser with live Crypto.com candles,
  so it stays current even if this source lags.
- data/macro.json   : US macro series from FRED (no API key needed).
- data/onchain.json : Bitcoin on-chain series from BGeometrics (history accumulates).
- data/derivatives.json : daily long/short account ratio, open interest and taker
  buy/sell volume for BTC, ETH and SOL perpetuals (OKX public API, no key).

Each source is optional: if one fails, the previous file is kept.
"""
import csv, io, json, os, sys, time, urllib.request
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data")
UA = {"User-Agent": "twp-terminal-data/1.0 (+https://github.com/cryptowmal/buy-zones)"}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def save(name, obj):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    print("wrote", name)


def history():
    out = {}
    for asset in ("btc", "eth"):
        text = get(f"https://raw.githubusercontent.com/coinmetrics/data/master/csv/{asset}.csv", 120)
        rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get("PriceUSD")]
        if asset == "btc":
            rows = [r for r in rows if r["time"] >= "2010-07-18"]
        start = date.fromisoformat(rows[0]["time"])
        closes, prev = [], None
        # one value per calendar day; forward-fill any missing day
        cur = start
        by_day = {r["time"]: float(r["PriceUSD"]) for r in rows}
        end = date.fromisoformat(rows[-1]["time"])
        while cur <= end:
            v = by_day.get(cur.isoformat(), prev)
            prev = v
            closes.append(round(v, 2) if v >= 1 else round(v, 4))
            cur = date.fromordinal(cur.toordinal() + 1)
        out[asset] = {"start": start.isoformat(), "c": closes}
    out["source"] = "Coin Metrics community data"
    out["built"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    save("history.json", out)


FRED = {
    # id: (label, transform)
    "DFF": ("Fed funds rate", "level"),
    "CPIAUCSL": ("CPI inflation (YoY)", "yoy"),
    "CPILFESL": ("Core CPI (YoY)", "yoy"),
    "T10Y2Y": ("10Y minus 2Y yield", "level"),
    "DGS10": ("10-year Treasury yield", "level"),
    "M2SL": ("M2 money supply (YoY)", "yoy"),
    "UNRATE": ("Unemployment rate", "level"),
    "DTWEXBGS": ("US dollar index (broad)", "level"),
    # Added Dec 2026. All Federal Reserve / US government series (public domain).
    "WALCL": ("Fed balance sheet ($bn)", "bn_from_mn"),
    "WTREGEN": ("Treasury General Account ($bn)", "level"),
    "RRPONTSYD": ("Overnight reverse repo ($bn)", "level"),
    "DFII10": ("10-year real yield", "level"),
    "T10YIE": ("10-year inflation expectation", "level"),
    "SAHMREALTIME": ("Sahm rule recession indicator", "level"),
    "ICSA": ("Initial jobless claims (thousands)", "thousands"),
    "NFCI": ("Financial conditions index", "level"),
    # NOT added on purpose: SP500, NASDAQCOM, VIXCLS, BAMLH0A0HYM2. FRED carries them, but the
    # index owners (S&P Dow Jones Indices, Nasdaq, Cboe, ICE) reserve the rights, and this is a
    # paid product. Only add them with a licence or from a source that allows redistribution.
}


def fred_rows(sid):
    """[(date, value)] for a FRED series. Uses the official API when a free key is set
    (repo secret FRED_API_KEY, passed in by the workflow), else the public graph CSV with
    retries. The graph CSV started answering 403 to scripted requests in Dec 2026."""
    key = os.environ.get("FRED_API_KEY")
    if key:
        j = json.loads(get("https://api.stlouisfed.org/fred/series/observations?series_id="
                           f"{sid}&observation_start=2015-01-01&file_type=json&api_key={key}"))
        return [(o["date"], float(o["value"])) for o in j.get("observations", []) if o.get("value") not in ("", ".")]
    err = None
    for attempt in range(2):
        try:
            text = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=2015-01-01", 20)
            rows = list(csv.reader(io.StringIO(text)))[1:]
            return [(r[0], float(r[1])) for r in rows if len(r) > 1 and r[1] not in ("", ".")]
        except Exception as e:
            err = e
            time.sleep(5 * (attempt + 1))
    raise err


def macro():
    # Start from the previous file so a series that fails today is kept instead of vanishing.
    # (On 19 Dec 2026 the live macro.json had only UNRATE left because every other FRED
    # download failed in that run and the file was overwritten.)
    try:
        series = json.load(open(os.path.join(OUT, "macro.json"))).get("series", {})
    except Exception:
        series = {}
    fresh = fails = 0
    for sid, (label, tf) in FRED.items():
        if fails >= 3 and not fresh:  # FRED is refusing us today: keep yesterday's data, don't burn the run
            print("FRED unreachable, keeping previous macro series", file=sys.stderr)
            break
        try:
            pts = fred_rows(sid)
        except Exception as e:  # keep going without this series (the previous copy is kept)
            print("skip", sid, e, file=sys.stderr)
            fails += 1
            continue
        time.sleep(1)  # be gentle: 16 back-to-back requests is what trips the limit
        if tf == "yoy":  # monthly series -> year-over-year %
            idx = {d: v for d, v in pts}
            yo = []
            for d, v in pts:
                prev = idx.get(f"{int(d[:4]) - 1}{d[4:]}")
                if prev:
                    yo.append((d, round((v / prev - 1) * 100, 2)))
            pts = yo
        elif tf == "bn_from_mn":  # WALCL is in $ millions
            pts = [(d, round(v / 1000, 1)) for d, v in pts]
        elif tf == "thousands":  # ICSA is a head count
            pts = [(d, round(v / 1000, 1)) for d, v in pts]
        if len(pts) > 1200:  # thin daily series to weekly-ish points for the chart
            step = len(pts) // 600
            pts = pts[::step] + ([pts[-1]] if pts[::step][-1] != pts[-1] else [])
        if not pts:
            continue
        series[sid] = {"label": label, "d": [p[0] for p in pts], "v": [p[1] for p in pts]}
        fresh += 1
    # Net liquidity = Fed balance sheet - Treasury General Account - reverse repo, all in $bn, weekly (Wednesdays)
    try:
        w = dict(zip(series["WALCL"]["d"], series["WALCL"]["v"]))
        tga = dict(zip(series["WTREGEN"]["d"], series["WTREGEN"]["v"]))
        rrp = sorted(zip(series["RRPONTSYD"]["d"], series["RRPONTSYD"]["v"]))
        def rrp_on(d):
            v = None
            for dd, vv in rrp:
                if dd > d:
                    break
                v = vv
            return v
        pts = [(d, round(w[d] - tga[d] - (rrp_on(d) or 0), 1)) for d in sorted(w) if d in tga]
        if pts:
            series["NETLIQ"] = {"label": "Net liquidity ($bn)", "d": [p[0] for p in pts], "v": [p[1] for p in pts]}
    except KeyError:
        pass
    if not series:
        raise RuntimeError("no FRED series fetched")
    if not fresh:  # nothing new: leave the previous file untouched
        raise RuntimeError("no FRED series fetched, previous macro.json kept")
    save("macro.json", {"series": series, "source": "FRED, Federal Reserve Bank of St. Louis",
                        "built": datetime.now(timezone.utc).isoformat(timespec="minutes")})


ONCHAIN = [  # BGeometrics free plan: 10 requests/hour, 15/day, so keep this list at 10 or fewer
    "realized-price", "sth-realized-price", "lth-realized-price", "mvrv-zscore", "nupl",
    "asopr", "puell-multiple", "etf-flow-btc", "funding-rate",
]
# Extra series fetched one per day in rotation (the free plan has no room for more per run).
# History accumulates in onchain.json, so each one keeps growing; on a paid BGeometrics plan,
# move them into ONCHAIN instead. The terminal shows "supply-in-profit-pct" and
# "percent-lth-in-loss" as cards automatically once they exist.
ONCHAIN_ROTATE = [
    "supply-in-profit-pct", "percent-lth-in-loss", "percent-sth-in-loss",
    "exchange-netflow-btc", "eth-etf-flows-usd",
]


def onchain():
    path = os.path.join(OUT, "onchain.json")
    try:
        old = json.load(open(path))
    except Exception:
        old = {"series": {}}
    series, got = old.get("series", {}), 0
    extra = ONCHAIN_ROTATE[date.today().toordinal() % len(ONCHAIN_ROTATE)]
    for m in ONCHAIN + [extra]:
        try:
            rows = json.loads(get(f"https://bitcoin-data.com/v1/{m}"))
        except Exception as e:
            print("skip", m, e, file=sys.stderr)
            continue
        pts = {}
        for r in rows if isinstance(rows, list) else []:
            d = r.get("d") or r.get("theDay")
            val = next((v for k, v in r.items() if k not in ("d", "unixTs", "theDay")), None)
            try:
                pts[d[:10]] = round(float(val), 6)
            except (TypeError, ValueError):
                pass
        if not pts:
            continue
        prev = dict(zip(series.get(m, {}).get("d", []), series.get(m, {}).get("v", [])))
        prev.update(pts)  # keep history we already stored, add/refresh the new days
        ds = sorted(prev)
        series[m] = {"d": ds, "v": [prev[d] for d in ds]}
        got += 1
    if not got:
        raise RuntimeError("no on-chain series fetched")
    save("onchain.json", {"series": series, "source": "BGeometrics (bitcoin-data.com)",
                          "built": datetime.now(timezone.utc).isoformat(timespec="minutes")})


OKX = "https://www.okx.com/api/v5/rubik/stat/"


def derivatives():
    """Daily long/short account ratio, open interest + volume and taker buy/sell volume (OKX).
    OKX's rubik endpoints send no CORS header, so the browser can't read them directly.
    Binance futures data would be the usual source but returns HTTP 451 from US-hosted
    GitHub runners, so OKX is used. History accumulates like onchain.json."""
    path = os.path.join(OUT, "derivatives.json")
    try:
        old = json.load(open(path))
    except Exception:
        old = {"series": {}}
    series, got = old.get("series", {}), 0
    jobs = []
    for ccy in ("BTC", "ETH", "SOL"):
        jobs += [
            (f"{ccy}-ls", f"contracts/long-short-account-ratio?ccy={ccy}&period=1D", lambda r: float(r[1])),
            (f"{ccy}-oi", f"contracts/open-interest-volume?ccy={ccy}&period=1D", lambda r: round(float(r[1]) / 1e6, 1)),  # $m
            (f"{ccy}-taker", f"taker-volume?ccy={ccy}&instType=CONTRACTS&period=1D",
             lambda r: round(float(r[2]) / (float(r[1]) + float(r[2])) * 100, 2)),  # % of volume that was taker buys
        ]
    for key, q, f in jobs:
        try:
            rows = json.loads(get(OKX + q)).get("data", [])
        except Exception as e:
            print("skip", key, e, file=sys.stderr)
            continue
        pts = {}
        for r in rows:
            try:
                d = datetime.fromtimestamp(int(r[0]) / 1000, timezone.utc).date().isoformat()
                pts[d] = f(r)
            except (TypeError, ValueError, IndexError, ZeroDivisionError):
                pass
        if not pts:
            continue
        prev = dict(zip(series.get(key, {}).get("d", []), series.get(key, {}).get("v", [])))
        prev.update(pts)
        ds = sorted(prev)[-1500:]
        series[key] = {"d": ds, "v": [prev[d] for d in ds]}
        got += 1
    if not got:
        raise RuntimeError("no derivatives series fetched")
    save("derivatives.json", {"series": series, "source": "OKX public market data",
                              "built": datetime.now(timezone.utc).isoformat(timespec="minutes")})


if __name__ == "__main__":
    ok = 0
    for job in (history, macro, onchain, derivatives):
        try:
            job(); ok += 1
        except Exception as e:
            print(job.__name__, "failed:", e, file=sys.stderr)
    sys.exit(0 if ok else 1)
