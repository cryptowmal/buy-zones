"""Builds the static data files the TWP Terminal reads.

Runs daily in GitHub Actions (see .github/workflows/terminal-data.yml).
- data/history.json : BTC and ETH daily closes (Coin Metrics community data).
  The terminal tops this up in the browser with live Crypto.com candles,
  so it stays current even if this source lags.
- data/macro.json   : US macro series from FRED (no API key needed).

Each source is optional: if one fails, the previous file is kept.
"""
import csv, io, json, os, sys, urllib.request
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
}


def macro():
    series = {}
    for sid, (label, tf) in FRED.items():
        try:
            text = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=2015-01-01")
        except Exception as e:  # keep going without this series
            print("skip", sid, e, file=sys.stderr)
            continue
        rows = list(csv.reader(io.StringIO(text)))[1:]
        pts = [(r[0], float(r[1])) for r in rows if len(r) > 1 and r[1] not in ("", ".")]
        if tf == "yoy":  # monthly series -> year-over-year %
            idx = {d: v for d, v in pts}
            yo = []
            for d, v in pts:
                prev = idx.get(f"{int(d[:4]) - 1}{d[4:]}")
                if prev:
                    yo.append((d, round((v / prev - 1) * 100, 2)))
            pts = yo
        if len(pts) > 1200:  # thin daily series to weekly-ish points for the chart
            step = len(pts) // 600
            pts = pts[::step] + ([pts[-1]] if pts[::step][-1] != pts[-1] else [])
        series[sid] = {"label": label, "d": [p[0] for p in pts], "v": [p[1] for p in pts]}
    if not series:
        raise RuntimeError("no FRED series fetched")
    save("macro.json", {"series": series, "source": "FRED, Federal Reserve Bank of St. Louis",
                        "built": datetime.now(timezone.utc).isoformat(timespec="minutes")})


if __name__ == "__main__":
    ok = 0
    for job in (history, macro):
        try:
            job(); ok += 1
        except Exception as e:
            print(job.__name__, "failed:", e, file=sys.stderr)
    sys.exit(0 if ok else 1)
