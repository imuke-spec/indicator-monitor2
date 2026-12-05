#!/usr/bin/env python3
"""Build a read-only BTC/ETH/SOL market scan from Kraken public 4-hour candles."""
import json, math, os, urllib.request
from datetime import datetime, timezone

ASSETS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
BASE = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"

def get_candles(symbol, interval=240):
    pair = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}[symbol]
    url = BASE.format(pair=pair, interval=interval)
    req = urllib.request.Request(url, headers={"User-Agent": "indicator-monitor2/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode())
    if payload.get("error"):
        raise RuntimeError(f"Kraken API error for {symbol}: {payload['error']}")
    series = next((value for key, value in payload["result"].items() if key != "last"), [])
    if len(series) < 60:
        raise RuntimeError(f"Insufficient candles for {symbol}: received {len(series)}")
    return [{"open_time": int(x[0])*1000, "high": float(x[2]), "low": float(x[3]),
             "close": float(x[4]), "volume": float(x[6])} for x in series]

def ema(values, period):
    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = item * alpha + value * (1 - alpha)
    return value

def rsi(values, period=14):
    changes = [values[i] - values[i-1] for i in range(len(values)-period, len(values))]
    gains = sum(max(x, 0) for x in changes) / period
    losses = sum(max(-x, 0) for x in changes) / period
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100 - 100 / (1 + rs)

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
        "leverage_scenarios": leverage,\n        "accumulation": accumulation_signal(symbol),
        "candle_close_time_utc_ms": candles[-1]["open_time"] + 4*60*60*1000
    }

def main():
    results, errors = [], []
    for name, symbol in ASSETS.items():
        try:
            results.append(analyse(name, symbol))
        except Exception as exc:
            errors.append({"asset": name, "error": str(exc)})
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Kraken public 4-hour OHLC candles",
        "timeframe": "4h market scan + completed 1d accumulation signals",
        "assets": results,
        "errors": errors,
        "toros_product_data": "Not fetched. Leverage rows are hypothetical underlying-return scenarios, not Toros NAV, live leverage or product signals.",
        "accumulation_plan": {"BTC": {"initial_usd": 500, "dip_usd": 250, "recovery_usd": 250}, "ETH": {"initial_usd": 200, "dip_usd": 100, "recovery_usd": 100}, "cash_reserve_usd": 600},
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
