#!/usr/bin/env python3
"""Build a read-only BTC/ETH/SOL market scan from Kraken public 4-hour candles."""
import json, math, os, urllib.request
from functools import lru_cache
from datetime import datetime, timezone

from scripts.intelligence_primitives import completed_candles, validate_candles
from scripts.public_market_data import fetch_market_snapshots
from scripts.marketlight_data import fetch_marketlight_snapshots
from scripts.derivatives_fallback import fetch_derivatives_fallback
from scripts.orderbook_intelligence import fetch_orderbook_intelligence
from scripts.shadow_signals import build_shadow_signals
from scripts.coinpred_onchain import fetch_coinpred_onchain

ASSETS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
BASE = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"

@lru_cache(maxsize=6)
def get_candles(symbol, interval=240):
    """Fetch and validate each asset/timeframe snapshot once per scan process."""
    pair = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}[symbol]
    url = BASE.format(pair=pair, interval=interval)
    req = urllib.request.Request(url, headers={"User-Agent": "indicator-monitor2/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode())
    if payload.get("error"):
        raise RuntimeError(f"Kraken API error for {symbol}: {payload['error']}")
    series = next((value for key, value in payload["result"].items() if key != "last"), [])
    rows = [{
        "open_time": int(x[0]) * 1000,
        "open": float(x[1]),
        "high": float(x[2]),
        "low": float(x[3]),
        "close": float(x[4]),
        "volume": float(x[6]),
    } for x in series]
    checked = validate_candles(rows)
    if checked.rejected:
        raise RuntimeError(
            f"Rejected {checked.rejected} invalid/duplicate/out-of-order candles for {symbol}"
        )
    interval_ms = interval * 60 * 1000
    completed = completed_candles(
        checked.valid, interval_ms, int(datetime.now(timezone.utc).timestamp() * 1000)
    )
    if len(completed) < 60:
        raise RuntimeError(
            f"Insufficient completed candles for {symbol}: received {len(completed)}"
        )
    return completed

def ema(values, period):
    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = item * alpha + value * (1 - alpha)
    return value

def rsi(values, period=14):
    """Wilder RSI using an initial simple-average seed and recursive smoothing."""
    if period <= 0 or len(values) < period + 1:
        raise ValueError(f"RSI({period}) needs at least {period + 1} closes")
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = ((period - 1) * avg_gain + gain) / period
        avg_loss = ((period - 1) * avg_loss + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)

def ema_series(values, period):
    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period
    out = [None] * (period - 1) + [value]
    for item in values[period:]:
        value = item * alpha + value * (1 - alpha)
        out.append(value)
    return out

def accumulation_signal(symbol):
    # Ignore Kraken's final, still-forming daily candle.
    candles = get_candles(symbol, interval=1440)
    closes = [x["close"] for x in candles]
    if len(closes) < 60:
        raise RuntimeError(f"Insufficient completed daily candles for {symbol}")
    price, previous = closes[-1], closes[-2]
    rsi_now, rsi_prev = rsi(closes), rsi(closes[:-1])
    e20 = ema_series(closes, 20)
    ema_now, ema_prev = e20[-1], e20[-2]
    e12, e26 = ema_series(closes, 12), ema_series(closes, 26)
    macd = [a-b if a is not None and b is not None else None for a,b in zip(e12,e26)]
    valid = [x for x in macd if x is not None]
    sig = ema_series(valid, 9)
    macd_now, macd_prev = valid[-1], valid[-2]
    sig_now, sig_prev = sig[-1], sig[-2]
    drawdown = (price / max(closes[-21:]) - 1) * 100
    if price > ema_now and ema_now > ema_prev and macd_now > sig_now and macd_prev <= sig_prev:
        status, reason, tranche = "RECOVERY CONFIRMED", "Daily close above a rising EMA20 with a fresh bullish MACD crossover.", "Recovery tranche"
    elif drawdown <= -5 and rsi_now < 42 and rsi_now > rsi_prev and price > previous:
        status, reason, tranche = "ADD ON DIP WATCH", "At least 5% below the 20-day high; RSI is improving and price closed higher.", "Dip tranche"
    elif rsi_prev <= 30 and rsi_now > 30 and price > previous:
        status, reason, tranche = "FIRST TRANCHE WATCH", "Daily RSI recovered above 30 and price closed higher; this is an early reversal signal.", "Initial tranche"
    else:
        status, reason, tranche = "WAIT", "No completed-daily-candle accumulation trigger is active.", "Keep reserve"
    return {
        "status": status, "reason": reason, "tranche": tranche,
        "daily_close_usd": round(price, 8), "rsi14_daily": round(rsi_now, 2),
        "rsi14_previous": round(rsi_prev, 2), "ema20_daily": round(ema_now, 8),
        "drawdown_from_20d_high_pct": round(drawdown, 2),
        "macd_bullish": bool(macd_now > sig_now),
        "last_completed_daily_close_utc_ms": candles[-1]["open_time"] + 24*60*60*1000
    }


def pi_cycle_bottom():
    """Canonical Pi Cycle Bottom: EMA150 below 0.745 * SMA471."""
    # Kraken's public OHLC endpoint returns a rolling history; discard its
    # final still-forming daily candle and require the full 471-day window.
    candles = get_candles("BTCUSDT", interval=1440)
    closes = [x["close"] for x in candles]
    if len(closes) < 472:
        raise RuntimeError(f"Pi Cycle Bottom needs at least 472 completed daily closes; got {len(closes)}")
    fast = ema_series(closes, 150)
    events = []
    ratios = []
    for i in range(470, len(closes)):
        slow = sum(closes[i-470:i+1]) / 471 * 0.745
        ratio = fast[i] / slow
        ratios.append({"date": datetime.fromtimestamp((candles[i]["open_time"]+86400000)/1000, timezone.utc).date().isoformat(),
                       "ratio": round(ratio, 5)})
        if i > 470:
            prev_slow = sum(closes[i-471:i]) / 471 * 0.745
            if fast[i] < slow and fast[i-1] >= prev_slow:
                events.append({
                    "date": datetime.fromtimestamp((candles[i]["open_time"]+86400000)/1000, timezone.utc).date().isoformat(),
                    "btc_close_usd": round(closes[i], 2),
                    "ratio": round(ratio, 5)
                })
    latest_fast = fast[-1]
    latest_slow = sum(closes[-471:]) / 471 * 0.745
    ratio = latest_fast / latest_slow
    gap_pct = (ratio - 1) * 100
    if ratio <= 1:
        status, label = "green", "BOTTOM CONDITION ACTIVE"
        explanation = "The 150-day EMA is at or below 0.745 × the 471-day SMA."
    elif ratio <= 1.10:
        status, label = "amber", "APPROACHING THRESHOLD"
        explanation = "The fast average is within 10% of the adjusted 471-day average; no bottom cross yet."
    else:
        status, label = "red", "NO BOTTOM SIGNAL"
        explanation = "The 150-day EMA remains more than 10% above the adjusted 471-day average."
    return {
        "formula": "EMA(150) / (0.745 × SMA(471)); signal when ratio crosses below 1.0",
        "status": status, "label": label, "explanation": explanation,
        "ratio": round(ratio, 5), "gap_to_threshold_pct": round(gap_pct, 2),
        "ema150_usd": round(latest_fast, 2),
        "adjusted_sma471_usd": round(latest_slow, 2),
        "last_completed_daily_close_usd": round(closes[-1], 2),
        "last_completed_daily_close_utc": datetime.fromtimestamp((candles[-1]["open_time"]+86400000)/1000, timezone.utc).date().isoformat(),
        "historical_crosses_in_available_data": events,
        "history_window_start": datetime.fromtimestamp((candles[470]["open_time"]+86400000)/1000, timezone.utc).date().isoformat(),
        "history_window_end": datetime.fromtimestamp((candles[-1]["open_time"]+86400000)/1000, timezone.utc).date().isoformat(),
        "published_historical_reference_crosses": [
            {"cycle": "2015 bear-market low", "approximate_cross_date": "2015-01-14"},
            {"cycle": "2018 bear-market low", "approximate_cross_date": "2018-12-16"},
            {"cycle": "2022 bear-market low", "approximate_cross_date": "2022-07-13"}
        ],
        "historical_reference_note": "Published reference dates; exact dates vary slightly by exchange, timezone and daily-close convention. They are not recalculated from Kraken's rolling history.",
        "history_note": "Crosses are calculated only within the daily candle history returned by Kraken; this rolling endpoint does not provide the full 2015/2018/2022 history."
    }

def analyse(name, symbol):
    candles = get_candles(symbol)
    closes = [x["close"] for x in candles]
    volumes = [x["volume"] for x in candles]
    price = closes[-1]
    e20, e50 = ema(closes[-60:], 20), ema(closes[-80:], 50)
    momentum = (price / closes[-7] - 1) * 100
    strength = rsi(closes)
    avg_volume = sum(volumes[-21:-1]) / 20
    rel_volume = volumes[-1] / avg_volume if avg_volume else 0
    true_ranges = []
    for i in range(len(candles)-14, len(candles)):
        cur, prev = candles[i], candles[i-1]
        true_ranges.append(max(cur["high"]-cur["low"], abs(cur["high"]-prev["close"]), abs(cur["low"]-prev["close"])))
    atr = sum(true_ranges) / len(true_ranges)
    score = 50 + (18 if e20 > e50 else -18) + (12 if price > e20 else -12)
    score += min(12, momentum*2) if momentum > 0 else -min(12, abs(momentum)*2)
    score += 10 if 50 <= strength <= 68 else (-12 if strength > 75 else (-8 if strength < 30 else 0))
    score += 5 if rel_volume > 1.2 else 0
    score = max(0, min(100, round(score)))
    signal = "BULLISH CANDIDATE" if score >= 68 else ("BEARISH CANDIDATE" if score <= 32 else "NO CLEAR EDGE")
    # Leveraged rows are hypothetical directional exposure scenarios, not live Toros NAVs.
    leverage = []
    for multiple in (2, 3):
        leverage.append({
            "multiple": multiple,
            "long_reference": round((price / closes[-7] - 1) * 100 * multiple, 3),
            "short_reference": round(-(price / closes[-7] - 1) * 100 * multiple, 3),
            "warning": "Simple 7-candle spot-return multiplication; excludes compounding, fees, funding, slippage, liquidation and vault mechanics."
        })
    return {
        "asset": name, "symbol": symbol, "price_usd": round(price, 8),
        "score": score, "signal": signal, "rsi14": round(strength, 2),
        "momentum_24h_pct": round(momentum, 3), "relative_volume": round(rel_volume, 3),
        "ema20": round(e20, 8), "ema50": round(e50, 8), "atr14": round(atr, 8),
        "atr_reference_below_price": round(price - 2*atr, 8),
        "leverage_scenarios": leverage,
        "accumulation": accumulation_signal(symbol),
        "pi_cycle_bottom": pi_cycle_bottom() if name == "BTC" else None,
        "candle_close_time_utc_ms": candles[-1]["open_time"] + 4*60*60*1000
    }

def main():
    results, errors = [], []
    for name, symbol in ASSETS.items():
        try:
            results.append(analyse(name, symbol))
        except Exception as exc:
            errors.append({"asset": name, "error": str(exc)})
    public_market_data = fetch_market_snapshots()
    marketlight_data = fetch_marketlight_snapshots()
    derivatives_fallback = fetch_derivatives_fallback()
    orderbook_intelligence = fetch_orderbook_intelligence()
    previous_scan = {}
    try:
        with open("data/scan.json", "r", encoding="utf-8") as previous_file:
            previous_scan = json.load(previous_file)
    except (OSError, json.JSONDecodeError):
        previous_scan = {}
    sol_row = next((row for row in results if row.get("asset") == "SOL"), {})
    coinpred_onchain = fetch_coinpred_onchain(previous_scan, sol_row.get("price_usd"))
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Kraken public 4-hour OHLC candles",
        "timeframe": "4h market scan + completed 1d accumulation signals",
        "assets": results,
        "public_market_data": public_market_data,
        "marketlight_data": marketlight_data,
        "derivatives_fallback": derivatives_fallback,
        "orderbook_intelligence": orderbook_intelligence,
        "shadow_signals": build_shadow_signals({
            "assets": results,
            "public_market_data": public_market_data,
            "marketlight_data": marketlight_data,
            "derivatives_fallback": derivatives_fallback,
            "coinpred_onchain": coinpred_onchain,
        }),
        "coinpred_onchain": coinpred_onchain,
        "errors": errors,
        "toros_product_data": "Not fetched. Leverage rows are hypothetical underlying-return scenarios, not Toros NAV, live leverage or product signals.",
        "disclaimer": "Research only; heuristic scores are not validated predictions or guaranteed profitable signals. Accumulation alerts are rule-based prompts, not trade instructions. No trades are placed."
    }
    os.makedirs("data", exist_ok=True)
    with open("data/scan.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    if errors and not results:
        print(json.dumps({"assets": len(results), "errors": errors}, indent=2))
        raise SystemExit("All market data requests failed; refusing to publish an empty scan.")
    print(json.dumps({"assets": len(results), "errors": errors}, indent=2))

if __name__ == "__main__":
    main()
