#!/usr/bin/env python3
"""Build point-in-time global-liquidity history and a conservative BTC backtest.

Only public, unauthenticated endpoints are used. The composite is a US macro
proxy plus global stablecoin supply, not a complete global money aggregate.
Signals use observations published on or before each date (no look-ahead).
"""
from __future__ import annotations
import csv, io, json, math, os, time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from bisect import bisect_right
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "liquidity_history.json"
START = date(2017, 1, 1)
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BINANCE = "https://api.binance.com/api/v3/klines"
STABLE = "https://stablecoins.llama.fi/stablecoincharts/all"
UA = "indicator-monitor2-liquidity-research/1.0"

SERIES = [
    dict(id="WALCL", name="Federal Reserve total assets", pillar="Central banks", weight=25, direction=1, window=90, factor=12, unit="USD millions", url="https://fred.stlouisfed.org/series/WALCL"),
    dict(id="M2SL", name="US M2 money supply", pillar="Money supply", weight=25, direction=1, window=90, factor=8, unit="USD billions", url="https://fred.stlouisfed.org/series/M2SL"),
    dict(id="WTREGEN", name="US Treasury General Account", pillar="Treasury plumbing", weight=10, direction=-1, window=90, factor=8, unit="USD millions", url="https://fred.stlouisfed.org/series/WTREGEN"),
    dict(id="RRPONTSYD", name="Fed overnight reverse repo", pillar="Treasury plumbing", weight=10, direction=-1, window=90, factor=6, unit="USD billions", url="https://fred.stlouisfed.org/series/RRPONTSYD"),
    dict(id="DFII10", name="US 10-year real yield", pillar="Financial conditions", weight=5, direction=-1, window=30, factor=12, kind="delta", unit="Percent", url="https://fred.stlouisfed.org/series/DFII10"),
    dict(id="DTWEXBGS", name="US broad trade-weighted dollar", pillar="Financial conditions", weight=5, direction=-1, window=30, factor=10, unit="Index", url="https://fred.stlouisfed.org/series/DTWEXBGS"),
    dict(id="BAMLH0A0HYM2", name="US high-yield credit spread", pillar="Financial conditions", weight=5, direction=-1, window=30, factor=10, kind="delta", unit="Percent", url="https://fred.stlouisfed.org/series/BAMLH0A0HYM2"),
]
PILLARS = [
    ("Central banks", 25, ["WALCL"]),
    ("Money supply", 25, ["M2SL"]),
    ("Treasury plumbing", 20, ["WTREGEN", "RRPONTSYD"]),
    ("Financial conditions", 15, ["DFII10", "DTWEXBGS", "BAMLH0A0HYM2"]),
    ("Crypto liquidity", 15, ["STABLE"]),
]

def get(url: str, retries: int = 4) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urlopen(req, timeout=45) as response:
                return response.read()
        except Exception as exc:
            last = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"GET failed: {url}: {last}")

def fred_series(meta: dict) -> list[dict]:
    raw = get(FRED + "?" + urlencode({"id": meta["id"]})).decode("utf-8-sig")
    rows = []
    for row in csv.DictReader(io.StringIO(raw)):
        try:
            d = date.fromisoformat(row["observation_date"])
            v = float(row[meta["id"]])
            if math.isfinite(v):
                rows.append({"date": d.isoformat(), "value": v})
        except (ValueError, KeyError, TypeError):
            continue
    if len(rows) < 2:
        raise RuntimeError(f"Insufficient FRED observations for {meta['id']}")
    return rows

def stable_series() -> list[dict]:
    data = json.loads(get(STABLE).decode("utf-8"))
    out = []
    for item in data:
        try:
            d = datetime.fromtimestamp(int(item["date"]), tz=timezone.utc).date()
            value = float(item["totalCirculatingUSD"]["peggedUSD"])
            if math.isfinite(value) and value > 0:
                out.append({"date": d.isoformat(), "value": value})
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if len(out) < 30:
        raise RuntimeError("Insufficient DefiLlama stablecoin observations")
    return out

def btc_daily() -> list[dict]:
    # Binance public BTCUSDT daily candles, paginated backwards/forwards.
    start_ms = int(datetime.combine(START, datetime.min.time(), tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    cursor, rows = start_ms, []
    while cursor < end_ms:
        query = urlencode({"symbol": "BTCUSDT", "interval": "1d", "startTime": cursor, "endTime": end_ms, "limit": 1000})
        batch = json.loads(get(BINANCE + "?" + query).decode("utf-8"))
        if not batch:
            break
        for k in batch:
            d = datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc).date()
            close = float(k[4])
            if math.isfinite(close) and close > 0:
                rows.append({"date": d.isoformat(), "close": close})
        next_cursor = int(batch[-1][0]) + 86400000
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        if len(batch) < 1000:
            break
        time.sleep(0.15)
    dedup = {x["date"]: x for x in rows}
    result = sorted(dedup.values(), key=lambda x: x["date"])
    if len(result) < 300:
        raise RuntimeError("Insufficient Binance BTC daily candles")
    return result

def lookup(observations: list[dict], dates: list[str], target: str):
    i = bisect_right(dates, target) - 1
    return observations[i] if i >= 0 else None

def score_one(meta: dict, obs: list[dict], dates: list[str], day: str):
    latest = lookup(obs, dates, day)
    if latest is None:
        return None
    baseline_day = (date.fromisoformat(day) - timedelta(days=meta.get("window", 90))).isoformat()
    prior = lookup(obs, dates, baseline_day)
    if prior is None or prior["value"] == 0:
        return None
    delta = latest["value"] - prior["value"]
    change_pct = delta / prior["value"] * 100
    magnitude = delta if meta.get("kind") == "delta" else change_pct
    raw = max(0.0, min(100.0, 50.0 + meta["direction"] * magnitude * meta["factor"]))
    return {
        "id": meta["id"], "score": round(raw, 2), "latest": latest["value"],
        "latest_date": latest["date"], "prior": prior["value"], "prior_date": prior["date"],
        "change_pct": round(change_pct, 4), "age_days": (date.fromisoformat(day)-date.fromisoformat(latest["date"])).days,
    }

def composite_for_day(day: str, data: dict, date_index: dict) -> dict | None:
    components = {}
    for meta in SERIES:
        if meta["id"] not in data:
            continue
        result = score_one(meta, data[meta["id"]], date_index[meta["id"]], day)
        if result is not None:
            components[meta["id"]] = result
    stable_meta = dict(id="STABLE", direction=1, window=90, factor=3)
    if "STABLE" in data:
        stable = score_one(stable_meta, data["STABLE"], date_index["STABLE"], day)
        if stable is not None:
            components["STABLE"] = stable
    pillar_rows = []
    active_weight = 0
    weighted = 0.0
    for name, weight, ids in PILLARS:
        vals = [components[x]["score"] for x in ids if x in components]
        if vals:
            pscore = sum(vals) / len(vals)
            weighted += pscore * weight
            active_weight += weight
            pillar_rows.append({"name": name, "score": round(pscore, 2), "weight": weight, "available": len(vals), "expected": len(ids)})
        else:
            pillar_rows.append({"name": name, "score": None, "weight": weight, "available": 0, "expected": len(ids)})
    if active_weight < 50:
        return None
    return {
        "score": round(weighted / active_weight, 2),
        "coverage": active_weight,
        "components": components,
        "pillars": pillar_rows,
    }

def max_drawdown(equity: list[float]) -> float:
    peak, worst = equity[0], 0.0
    for value in equity:
        peak = max(peak, value)
        if peak:
            worst = min(worst, value / peak - 1)
    return worst * 100

def performance(returns: list[float], equity: list[float]) -> dict:
    if not returns or not equity:
        return {}
    total = equity[-1] - 1
    years = len(returns) / 365.25
    cagr = (equity[-1] ** (1 / years) - 1) * 100 if years > 0 and equity[-1] > 0 else None
    mean = sum(returns) / len(returns)
    variance = sum((x - mean) ** 2 for x in returns) / max(1, len(returns)-1)
    vol = math.sqrt(variance) * math.sqrt(365.25)
    sharpe = mean / math.sqrt(variance) * math.sqrt(365.25) if variance > 0 else None
    return {"total_return_pct": round(total * 100, 2), "cagr_pct": round(cagr, 2) if cagr is not None else None,
            "max_drawdown_pct": round(max_drawdown(equity), 2), "annualised_volatility_pct": round(vol * 100, 2),
            "sharpe_rf0": round(sharpe, 2) if sharpe is not None else None}

def build_backtest(history: list[dict]) -> dict:
    # Position is based on yesterday's completed signal and yesterday's close/SMA.
    # The resulting return is earned from yesterday's close to today's close.
    valid = [x for x in history if x.get("sma200") is not None and x.get("score") is not None]
    if len(valid) < 300:
        return {"status": "insufficient_history", "message": "At least 300 valid daily observations are required.", "observations": len(valid)}
    strategy_returns, strategy_equity = [], [1.0]
    hold_returns, hold_equity = [], [1.0]
    positions = []
    for i in range(1, len(valid)):
        prev, cur = valid[i-1], valid[i]
        ret = cur["btc_close"] / prev["btc_close"] - 1
        position = 1 if prev["score"] >= 60 and prev["btc_close"] > prev["sma200"] else 0
        strategy_ret = ret * position
        strategy_returns.append(strategy_ret)
        strategy_equity.append(strategy_equity[-1] * (1 + strategy_ret))
        hold_returns.append(ret)
        hold_equity.append(hold_equity[-1] * (1 + ret))
        positions.append(position)
    active = sum(positions)
    # Forward 30-day BTC returns by signal bucket; descriptive, not a tradable backtest.
    buckets = {"0-39": [], "40-59": [], "60-79": [], "80-100": []}
    for i, row in enumerate(valid[:-30]):
        future = valid[i+30]
        r = future["btc_close"] / row["btc_close"] - 1
        key = "0-39" if row["score"] < 40 else "40-59" if row["score"] < 60 else "60-79" if row["score"] < 80 else "80-100"
        buckets[key].append(r * 100)
    bucket_stats = {}
    for key, vals in buckets.items():
        bucket_stats[key] = {"observations": len(vals), "mean_forward_30d_return_pct": round(sum(vals)/len(vals),2) if vals else None,
                             "median_forward_30d_return_pct": round(sorted(vals)[len(vals)//2],2) if vals else None}
    return {
        "status": "complete",
        "method": "Long BTC spot only when prior-day liquidity score >= 60 AND prior-day close > 200-day SMA; otherwise cash. One-day signal lag; daily close-to-close returns.",
        "start": valid[1]["date"], "end": valid[-1]["date"], "observations": len(strategy_returns),
        "strategy": {**performance(strategy_returns, strategy_equity), "market_exposure_pct": round(active/len(positions)*100,2)},
        "buy_and_hold": performance(hold_returns, hold_equity),
        "forward_30d_by_score": bucket_stats,
        "caveats": ["No fees, slippage, taxes or custody costs.", "Cash earns 0%; no leverage.", "BTCUSDT is a USD proxy and excludes exchange-specific execution effects.", "This is an exploratory in-sample historical test, not proof of predictive power.", "Macro observations are forward-filled only after their observation date; historical publication/revision vintages are not available, so release-time look-ahead may remain for revised macro series."]
    }

def main():
    data, failures = {}, []
    for meta in SERIES:
        try:
            data[meta["id"]] = fred_series(meta)
            print(f"Fetched {meta['id']}: {len(data[meta['id']])} observations")
        except Exception as exc:
            failures.append({"id": meta["id"], "error": str(exc)})
            print(f"WARNING {meta['id']}: {exc}")
    try:
        data["STABLE"] = stable_series()
        print(f"Fetched STABLE: {len(data['STABLE'])} observations")
    except Exception as exc:
        failures.append({"id": "STABLE", "error": str(exc)})
        print(f"WARNING STABLE: {exc}")
    btc = btc_daily()
    print(f"Fetched BTC daily candles: {len(btc)}")
    if len(data) < 4:
        raise RuntimeError("Too few liquidity data sources succeeded; refusing to publish a misleading score.")
    date_index = {key: [x["date"] for x in vals] for key, vals in data.items()}
    closes, sma_values = [], []
    rolling = []
    for row in btc:
        closes.append(row["close"])
        rolling.append(row["close"])
        if len(rolling) > 200:
            rolling.pop(0)
        sma_values.append(sum(rolling)/len(rolling) if len(rolling) == 200 else None)
    history = []
    for i, row in enumerate(btc):
        if row["date"] < "2017-01-01":
            continue
        composite = composite_for_day(row["date"], data, date_index)
        if composite is None:
            continue
        history.append({
            "date": row["date"], "score": composite["score"], "coverage": composite["coverage"],
            "btc_close": round(row["close"], 2), "sma200": round(sma_values[i], 2) if sma_values[i] is not None else None,
            "components": composite["components"], "pillars": composite["pillars"],
        })
    backtest = build_backtest(history)
    payload = {
        "schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_note": "US monetary/financial series plus global stablecoin supply; not a full global M2 aggregate.",
        "sources": {**{m["id"]: {"name": m["name"], "url": m["url"], "unit": m["unit"]} for m in SERIES},
                    "STABLE": {"name": "Global stablecoin market cap", "url": STABLE, "unit": "USD"},
                    "BTC": {"name": "BTCUSDT daily candles", "url": "https://binance.com/en/trade/BTC_USDT", "unit": "USD"}},
        "failures": failures, "history_count": len(history),
        "history": history, "backtest": backtest,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(OUT)
    print(f"Wrote {OUT} ({len(history)} daily composite observations)")
    print(json.dumps(backtest, indent=2))

if __name__ == "__main__":
    main()
