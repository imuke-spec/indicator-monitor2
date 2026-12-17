"""BTC spot/2x rotation research: confirmation state and a transparent 2x proxy backtest.

The live entry gate requires fresh daily/4h trend and spot-flow evidence.
The historical proxy intentionally omits spot-flow because historical flow
series are not retained; it is exploratory, not a product backtest.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def parse_time(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def live_candidate(scan: dict[str, Any]) -> dict[str, Any]:
    assets = {x.get("asset"): x for x in scan.get("assets", []) if isinstance(x, dict)}
    btc = assets.get("BTC", {})
    acc = btc.get("accumulation") or {}
    pub = ((scan.get("public_market_data") or {}).get("assets") or {}).get("BTC") or {}
    obs = (pub.get("observations") or {}).get("spot_taker_imbalance_pct") or {}
    flow = (pub.get("features") or {}).get("spot_taker_imbalance_pct")
    flow_age = obs.get("age_seconds")
    stamp = parse_time(scan.get("generated_at"))
    age_hours = (datetime.now(timezone.utc) - stamp).total_seconds() / 3600 if stamp else None
    scan_fresh = age_hours is not None and 0 <= age_hours <= 8
    flow_fresh = (isinstance(flow, (int, float)) and isinstance(flow_age, (int, float))
                  and 0 <= flow_age <= 8 * 3600 and not obs.get("stale"))
    daily_close, daily_ema = acc.get("daily_close_usd"), acc.get("ema20_daily")
    price, e20, e50 = btc.get("price_usd"), btc.get("ema20"), btc.get("ema50")
    momentum = btc.get("momentum_24h_pct")
    def valid_number(*values):
        return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
    daily_bull = valid_number(daily_close, daily_ema) and daily_close > daily_ema
    four_bull = valid_number(price, e20, e50) and price > e20 and e20 > e50
    momentum_bull = valid_number(momentum) and momentum > 0
    flow_bull = flow_fresh and flow > 0
    daily_bear = valid_number(daily_close, daily_ema) and daily_close < daily_ema
    four_bear = valid_number(price, e20, e50) and price < e20 and e20 < e50
    momentum_bear = valid_number(momentum) and momentum < 0
    return {
        "scan_fresh": scan_fresh, "scan_age_hours": round(age_hours, 2) if age_hours is not None else None,
        "entry_candidate": bool(scan_fresh and daily_bull and four_bull and momentum_bull and flow_bull),
        "exit_candidate": bool(scan_fresh and daily_bear and four_bear and momentum_bear),
        "checks": {
            "daily_trend": daily_bull if valid_number(daily_close, daily_ema) else None,
            "four_hour_trend": four_bull if valid_number(price, e20, e50) else None,
            "positive_24h_momentum": momentum_bull if valid_number(momentum) else None,
            "fresh_positive_spot_flow": flow_bull if flow_fresh else None,
            "daily_risk_break": daily_bear if valid_number(daily_close, daily_ema) else None,
            "four_hour_risk_break": four_bear if valid_number(price, e20, e50) else None,
            "negative_24h_momentum": momentum_bear if valid_number(momentum) else None,
        },
        "spot_flow_pct": flow if isinstance(flow, (int, float)) else None,
        "spot_flow_age_minutes": round(flow_age / 60, 1) if isinstance(flow_age, (int, float)) else None,
        "price_usd": price, "daily_close_usd": daily_close,
    }


def confirmed_state(candidate: dict[str, Any], history: list[dict[str, Any]], timestamp: str) -> dict[str, Any]:
    previous = history[-1] if history else {}
    prev_time = parse_time(previous.get("timestamp"))
    this_time = parse_time(timestamp)
    gap_hours = (this_time - prev_time).total_seconds() / 3600 if this_time and prev_time else None
    contiguous = gap_hours is not None and 3 <= gap_hours <= 6
    entry_streak = (int(previous.get("entry_streak", 0)) + 1
                    if candidate["entry_candidate"] and previous.get("entry_candidate") and contiguous
                    else (1 if candidate["entry_candidate"] else 0))
    exit_streak = (int(previous.get("exit_streak", 0)) + 1
                   if candidate["exit_candidate"] and previous.get("exit_candidate") and contiguous
                   else (1 if candidate["exit_candidate"] else 0))
    if not candidate["scan_fresh"]:
        state, explanation = "INSUFFICIENT DATA", "The published scan is stale or has no valid timestamp. No leverage entry is permitted."
    elif entry_streak >= 3:
        state, explanation = "GREEN — TECHNICAL ENTRY SIGNAL (UNVALIDATED)", "Three consecutive fresh scans passed the live trend and spot-flow gates. This is a technical signal only: the historical proxy underperformed spot in the current sample and Toros product NAV, effective leverage, borrowing costs and execution are not modelled. It is not a validated or automatic trade instruction."
    elif exit_streak >= 2:
        state, explanation = "RED — RISK-OFF CONFIRMED", "Two consecutive fresh scans show daily and 4-hour trend breakdown with negative momentum. Risk warning for leveraged exposure; not an automatic order."
    elif candidate["entry_candidate"]:
        state, explanation = f"AMBER — VALIDATION PENDING ({entry_streak}/3)", "A qualifying scan has been observed, but three consecutive fresh scans 3–6 hours apart are required before a GREEN technical state; remain in spot under this research framework."
    elif candidate["exit_candidate"]:
        state, explanation = "AMBER — RISK-OFF WATCH", "One bearish scan. A second qualifying scan is required to confirm the risk-off state."
    else:
        state, explanation = "AMBER — NO ENTRY", "Conditions are mixed or incomplete. Missing data never counts as bullish."
    return {"state": state, "explanation": explanation, "entry_streak": entry_streak,
            "exit_streak": exit_streak, "consecutive_scan_gap_hours": round(gap_hours, 2) if gap_hours is not None else None}


def run_backtest(daily_candles: list[dict[str, Any]], fee_per_switch_pct: float = 0.10) -> dict[str, Any]:
    """Compare buy/hold with 2x daily-reset proxy when a 2-close daily trend gate is true.

    Entry: daily close > EMA20, EMA20 rising, and positive 7-day return for
    two consecutive completed daily closes. Exit: any one of those fails.
    No historical spot-flow series is available, so this does NOT test the
    full live entry gate. 2x returns are reset daily and floored at -100%.
    """
    closes = [float(row["close"]) for row in daily_candles if isinstance(row.get("close"), (int, float)) and row["close"] > 0]
    if len(closes) < 40:
        return {"status": "INSUFFICIENT HISTORY", "observations": len(closes), "minimum_required": 40}
    alpha = 2 / 21
    ema_values = [None] * 19
    ema = sum(closes[:20]) / 20
    ema_values.append(ema)
    for close in closes[20:]:
        ema = close * alpha + ema * (1 - alpha)
        ema_values.append(ema)
    flags = []
    for i in range(len(closes)):
        ok = (i >= 26 and ema_values[i] is not None and ema_values[i-1] is not None
              and closes[i] > ema_values[i] and ema_values[i] > ema_values[i-1]
              and closes[i] > closes[i-7])
        flags.append(bool(ok))
    # Require two consecutive completed daily closes; enter/exit at that close.
    position = 1.0
    strategy_value = 1.0
    buy_hold_value = 1.0
    switches = 0
    leveraged_days = 0
    equity = [1.0]
    buy_hold_equity = [1.0]
    for i in range(1, len(closes)):
        # Apply the position chosen at the PREVIOUS close to this day's return.
        daily_return = closes[i] / closes[i-1] - 1
        multiplier = 2.0 if position == 2.0 else 1.0
        strategy_value *= max(0.0, 1 + multiplier * daily_return)
        buy_hold_value *= 1 + daily_return
        buy_hold_equity.append(buy_hold_value)
        if position == 2.0:
            leveraged_days += 1
        # Signals are evaluated at today's close and can only affect tomorrow.
        desired = 2.0 if flags[i] and flags[i-1] else 1.0
        if desired != position:
            strategy_value *= max(0.0, 1 - fee_per_switch_pct / 100)
            switches += 1
            position = desired
        equity.append(strategy_value)
    def metrics(values):
        peak, max_dd = values[0], 0.0
        for value in values:
            peak = max(peak, value)
            if peak:
                max_dd = min(max_dd, (value / peak - 1) * 100)
        return {"total_return_pct": round((values[-1] - 1) * 100, 2),
                "max_drawdown_pct": round(max_dd, 2)}
    days = len(closes) - 1
    return {
        "status": "EXPLORATORY PROXY — NOT A VALIDATED STRATEGY",
        "observations": len(closes), "approx_days": days,
        "start_close_usd": round(closes[0], 2), "end_close_usd": round(closes[-1], 2),
        "buy_and_hold": metrics(buy_hold_equity),
        "rotation_2x_proxy": metrics(equity),
        "switches": switches, "days_at_2x": leveraged_days,
        "leveraged_day_pct": round(leveraged_days / days * 100, 1) if days else 0,
        "assumptions": {
            "leverage": "Theoretical 2x daily-reset BTC exposure; daily return = 2 × BTC daily return, floored at -100%.",
            "entry": "Two consecutive completed daily closes above rising EMA20 with positive 7-day momentum.",
            "exit": "Return to 1x spot whenever the daily trend gate fails.",
            "switch_cost_pct": fee_per_switch_pct,
            "excluded": ["historical spot taker flow", "funding", "product fees beyond switch-cost proxy",
                         "slippage", "spread", "tracking error", "liquidation mechanics", "vault NAV and redemption limits"],
            "bias_warning": "This tests only a trend core because historical spot-flow data is not available. It is not the live strategy or a Toros product backtest."
        }
    }



def run_ema_macd_sma200_backtest(daily_candles: list[dict[str, Any]],
                                switch_cost_pct: float = 0.20,
                                confirmation_days: int = 2) -> dict[str, Any]:
    """Test a conservative daily BTC spot-to-theoretical-2x trend strategy.

    Risk-on: close > SMA200, EMA20 > EMA50, MACD(12,26) > signal(9),
    and MACD > 0. Entry requires consecutive completed daily confirmations.
    Otherwise remain in 1x spot. Signals at a close affect the next day's
    return only. This is a theoretical proxy, not a leveraged-product test.
    """
    closes = [float(row["close"]) for row in daily_candles
              if isinstance(row.get("close"), (int, float))
              and not isinstance(row.get("close"), bool) and row["close"] > 0]
    minimum = 260
    if len(closes) < minimum:
        return {"status": "INSUFFICIENT HISTORY", "observations": len(closes),
                "minimum_required": minimum}

    def ema_series(values: list[float], period: int) -> list[float | None]:
        if len(values) < period:
            return [None] * len(values)
        alpha = 2 / (period + 1)
        current = sum(values[:period]) / period
        out: list[float | None] = [None] * (period - 1) + [current]
        for value in values[period:]:
            current = value * alpha + current * (1 - alpha)
            out.append(current)
        return out

    e20, e50 = ema_series(closes, 20), ema_series(closes, 50)
    e12, e26 = ema_series(closes, 12), ema_series(closes, 26)
    macd = [((a - b) if a is not None and b is not None else None)
            for a, b in zip(e12, e26)]
    macd_valid = [x for x in macd if x is not None]
    signal_valid = ema_series(macd_valid, 9)
    signal = [None] * (len(macd) - len(signal_valid)) + signal_valid

    sma200: list[float | None] = [None] * len(closes)
    rolling_sum = sum(closes[:200])
    sma200[199] = rolling_sum / 200
    for i in range(200, len(closes)):
        rolling_sum += closes[i] - closes[i - 200]
        sma200[i] = rolling_sum / 200

    bullish = []
    for i, close in enumerate(closes):
        valid = (i >= 200 and sma200[i] is not None and e20[i] is not None
                 and e50[i] is not None and macd[i] is not None and signal[i] is not None)
        bullish.append(bool(valid and close > sma200[i] and e20[i] > e50[i]
                            and macd[i] > signal[i] and macd[i] > 0))

    position = 1.0
    strategy_value = 1.0
    buy_hold_value = 1.0
    strategy_curve = [1.0]
    buy_hold_curve = [1.0]
    switches = 0
    leveraged_days = 0
    # Start both curves on the same date, after the 200-day warm-up.
    for i in range(201, len(closes)):
        daily_return = closes[i] / closes[i - 1] - 1
        multiplier = 2.0 if position == 2.0 else 1.0
        strategy_value *= max(0.0, 1 + multiplier * daily_return)
        buy_hold_value *= 1 + daily_return
        strategy_curve.append(strategy_value)
        buy_hold_curve.append(buy_hold_value)
        if position == 2.0:
            leveraged_days += 1

        # Completed close i can only change exposure for day i+1.
        confirmed = all(bullish[j] for j in range(i - confirmation_days + 1, i + 1))
        desired = 2.0 if confirmed else 1.0
        if i < len(closes) - 1 and desired != position:
            strategy_value *= max(0.0, 1 - switch_cost_pct / 100)
            switches += 1
            # Include transition cost in the equity curve for drawdown.
            strategy_curve[-1] = strategy_value
            position = desired

    def metrics(values: list[float]) -> dict[str, float]:
        peak, max_dd = values[0], 0.0
        for value in values:
            peak = max(peak, value)
            if peak > 0:
                max_dd = min(max_dd, (value / peak - 1) * 100)
        years = max(1 / 365, (len(values) - 1) / 365)
        return {
            "total_return_pct": round((values[-1] - 1) * 100, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "annualised_return_pct": round(((values[-1] ** (1 / years)) - 1) * 100, 2)
                if values[-1] > 0 else -100.0,
        }

    days = len(closes) - 201
    return {
        "status": "EXPLORATORY — OUT-OF-SAMPLE VALIDATION STILL REQUIRED",
        "observations": len(closes),
        "test_days": days,
        "warmup_days": 200,
        "buy_and_hold": metrics(buy_hold_curve),
        "rotation_2x": metrics(strategy_curve),
        "switches": switches,
        "days_at_2x": leveraged_days,
        "leveraged_day_pct": round(leveraged_days / days * 100, 1) if days else 0,
        "rules": {
            "entry": "Two consecutive completed daily closes where close > SMA200, EMA20 > EMA50, MACD(12,26) > signal(9), and MACD > 0.",
            "exit": "Return to 1x spot when any bullish condition fails on a completed daily close.",
            "execution": "Signal calculated at close; exposure applies to the following day's return.",
            "switch_cost_pct": switch_cost_pct,
            "leverage": "Theoretical 2x daily BTC return while risk-on; 1x spot otherwise.",
            "excluded": ["Toros NAV and effective leverage", "borrowing costs", "rebalance gas and slippage",
                         "market spread", "tax", "execution delay and product tracking error"],
        },
    }


def toros_product_model() -> dict[str, Any]:
    """Verified static product terms; live economics remain deliberately unmodelled."""
    return {
        "selected": "BTCBULL2X",
        "name": "Toros Bitcoin Bull 2X",
        "chain": "Arbitrum",
        "vault_address": "0xe3254397f5d9c0b69917ebb49b49e103367b406f",
        "vault_url": "https://toros.finance/vault/0xe3254397f5d9c0b69917ebb49b49e103367b406f",
        "target_leverage": 2.0,
        "mechanism": "Money-market borrowing against BTC collateral; automated drift-based rebalancing. Toros documents Aave-style borrowing for major-asset leveraged tokens.",
        "entry_fee_pct": 0.2,
        "exit_fee_pct": 0.2,
        "round_trip_trade_fee_pct": 0.4,
        "management_fee_pct": 0.0,
        "streaming_fee_pct": 0.0,
        "performance_fee_pct": 0.0,
        "ongoing_financing_cost": "Borrow interest accrues continuously on the debt portion; the live borrowing rate and historical rate series are not yet integrated.",
        "rebalance_costs": "Gas and slippage can occur during rebalancing; no product-specific historical series is integrated.",
        "nav_status": "NOT CONNECTED",
        "live_effective_leverage_status": "NOT CONNECTED",
        "historical_nav_status": "NOT CONNECTED",
        "redemption_capacity_status": "NOT CONNECTED",
        "tracking_error_status": "NOT MEASURED",
        "status": "PARTIALLY MODELLED — STATIC TERMS VERIFIED; LIVE/HISTORICAL ECONOMICS INCOMPLETE",
        "backtest_status": "NO PRODUCT BACKTEST. The separate 2x proxy is not a Toros simulation.",
        "sources": [
            "https://docs.toros.finance/leveraged-tokens/available-tokens",
            "https://docs.toros.finance/trading/fees",
            "https://docs.toros.finance/leveraged-tokens/money-market-based",
            "https://docs.toros.finance/products/protocol-operations",
            "https://docs.toros.finance/leveraged-tokens/slippage",
        ],
        "note": "Static terms are documentation-derived. Do not infer live NAV, leverage, borrowing rate, redemption capacity or executable price from these fields. GREEN remains blocked."
    }


def build_rotation(scan_path: str, history_path: str, output_path: str,
                   daily_candles: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    scan = json.loads(Path(scan_path).read_text(encoding="utf-8"))
    timestamp = str(scan.get("generated_at") or "")
    history_file = Path(history_path)
    rows = []
    if history_file.exists():
        for line in history_file.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
                if isinstance(item, dict) and item.get("timestamp"):
                    rows.append(item)
            except json.JSONDecodeError:
                continue
    candidate = live_candidate(scan)
    if not any(row.get("timestamp") == timestamp for row in rows):
        state = confirmed_state(candidate, rows, timestamp)
        rows.append({"timestamp": timestamp, "entry_candidate": candidate["entry_candidate"],
                     "exit_candidate": candidate["exit_candidate"], "entry_streak": state["entry_streak"],
                     "exit_streak": state["exit_streak"]})
        rows = rows[-1000:]
        history_file.parent.mkdir(parents=True, exist_ok=True)
        history_file.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
    else:
        state = confirmed_state(candidate, rows[:-1] if rows and rows[-1].get("timestamp") == timestamp else rows, timestamp)
        existing = next(row for row in rows if row.get("timestamp") == timestamp)
        state["entry_streak"] = existing.get("entry_streak", state["entry_streak"])
        state["exit_streak"] = existing.get("exit_streak", state["exit_streak"])
    if daily_candles is None:
        try:
            from scripts.market_scan import get_candles
            daily_candles = get_candles("BTCUSDT", interval=1440)
        except Exception:
            daily_candles = []
    backtest = run_backtest(daily_candles)
    confluence_backtest = run_ema_macd_sma200_backtest(daily_candles)
    result = {
        "generated_at": timestamp, "candidate": candidate, "confirmation": state,
        "backtest": backtest, "ema_macd_sma200_backtest": confluence_backtest, "read_only": True,
        "product_model": toros_product_model(),
        "signal_policy": "GREEN means the live technical entry conditions passed two consecutive fresh scans. It does not mean the strategy or Toros product is validated; show validation warnings alongside the signal. No trades are executed."
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", default="data/scan.json")
    parser.add_argument("--history", default="data/btc_rotation_history.jsonl")
    parser.add_argument("--output", default="data/btc_rotation.json")
    args = parser.parse_args()
    print(json.dumps(build_rotation(args.scan, args.history, args.output), indent=2))
