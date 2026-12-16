"""Public Binance + Bybit derivatives snapshots. No API key required.

Venue observations remain separate: this module never sums contracts into a
whole-market aggregate. Missing endpoints are recorded, never neutral-filled.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ASSETS = ("BTC", "ETH", "SOL")
BINANCE = "https://fapi.binance.com/fapi/v1"
BINANCE_DATA = "https://fapi.binance.com/futures/data"
BYBIT = "https://api.bybit.com/v5/market"

def _get(url):
    req = Request(url, headers={"User-Agent": "indicator-monitor2/1.0", "Accept": "application/json"})
    with urlopen(req, timeout=12) as response:
        data = json.loads(response.read().decode("utf-8"))
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        raise ValueError("Unexpected provider response")
    if data.get("code") not in (None, 0, "0") or data.get("retCode", 0) not in (0, "0"):
        raise RuntimeError(str(data.get("msg") or data.get("retMsg") or "Provider error"))
    return data

def _rows(data):
    if isinstance(data, list):
        return data
    value = data.get("data", data.get("result", {}).get("list", []))
    return value if isinstance(value, list) else []

def _num(value):
    try:
        n = float(value)
        return n if n == n and abs(n) != float("inf") else None
    except (TypeError, ValueError, OverflowError):
        return None

def _request(url, errors, label, transport):
    try:
        return transport(url)
    except Exception as exc:
        errors[label] = str(exc)[:240]
        return {}

def fetch_derivatives_snapshots(now_utc=None, transport=None):
    """Fetch current public derivatives data for BTC, ETH and SOL."""
    get = transport or _get
    now = datetime.now(timezone.utc) if now_utc is None else datetime.fromisoformat(now_utc.replace("Z", "+00:00"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    stamp = now.isoformat()
    output = {"provider": "Binance + Bybit public APIs", "generated_at_utc": stamp,
              "configured": True, "read_only": True, "assets": {}, "unavailable": {},
              "method_note": "Venue-level observations only; not a whole-market aggregate."}
    for asset in ASSETS:
        symbol = asset + "USDT"
        errors, venues = {}, []
        # Binance USDⓈ-M perpetual endpoints.
        prem = _request(BINANCE + "/premiumIndex?" + urlencode({"symbol": symbol}), errors, "BINANCE funding", get)
        oi = _request(BINANCE + "/openInterest?" + urlencode({"symbol": symbol}), errors, "BINANCE open interest", get)
        oi_hist = _request(BINANCE_DATA + "/openInterestHist?" + urlencode({"symbol": symbol, "period": "4h", "limit": 2}), errors, "BINANCE OI history", get)
        ls_hist = _request(BINANCE_DATA + "/takerlongshortRatio?" + urlencode({"symbol": symbol, "period": "4h", "limit": 2}), errors, "BINANCE long short", get)
        b_features, b_updates, b_hist = {}, {}, {}
        rate = _num(prem.get("lastFundingRate"))
        if rate is not None:
            b_features["funding_rate"] = rate
            b_updates["funding_rate"] = int((_num(prem.get("time")) or now.timestamp() * 1000) / 1000)
        oi_units, mark = _num(oi.get("openInterest")), _num(prem.get("markPrice"))
        if oi_units is not None and mark is not None:
            b_features["open_interest_usd"] = oi_units * mark
            b_updates["open_interest_usd"] = int((_num(oi.get("time")) or now.timestamp() * 1000) / 1000)
        hist_rows = _rows(oi_hist)
        if len(hist_rows) >= 2:
            vals = [_num(x.get("sumOpenInterestValue")) for x in hist_rows]
            if all(v is not None for v in vals) and vals[-2] != 0:
                b_features["open_interest_change_pct"] = (vals[-1] / vals[-2] - 1) * 100
        ratio_rows = _rows(ls_hist)
        if ratio_rows:
            b_hist["long_short_ratio_history_4h"] = [
                {"t": int((_num(x.get("timestamp")) or 0) / 1000),
                 "r": _num(x.get("buySellRatio")),
                 "l": (_num(x.get("buyVol")) / ((_num(x.get("buyVol")) or 0) + (_num(x.get("sellVol")) or 0)) * 100) if ((_num(x.get("buyVol")) or 0) + (_num(x.get("sellVol")) or 0)) > 0 else None,
                 "s": (_num(x.get("sellVol")) / ((_num(x.get("buyVol")) or 0) + (_num(x.get("sellVol")) or 0)) * 100) if ((_num(x.get("buyVol")) or 0) + (_num(x.get("sellVol")) or 0)) > 0 else None}
                for x in ratio_rows if _num(x.get("buySellRatio")) is not None
            ]
        venues.append({"exchange": "BINANCE", "symbol": symbol, "features": b_features,
                       "histories": b_hist, "source_updates": b_updates})
        # Bybit V5 linear perpetual endpoints.
        ticker = _request(BYBIT + "/tickers?" + urlencode({"category": "linear", "symbol": symbol}), errors, "BYBIT ticker", get)
        by_oi = _request(BYBIT + "/open-interest?" + urlencode({"category": "linear", "symbol": symbol, "intervalTime": "4h", "limit": 2}), errors, "BYBIT open interest", get)
        by_ls = _request(BYBIT + "/account-ratio?" + urlencode({"category": "linear", "symbol": symbol, "period": "4h", "limit": 2}), errors, "BYBIT long short", get)
        tick_rows = _rows(ticker)
        y_features, y_updates, y_hist = {}, {}, {}
        if tick_rows:
            tick = tick_rows[0]
            val = _num(tick.get("fundingRate"))
            if val is not None:
                y_features["funding_rate"] = val
                y_updates["funding_rate"] = int(now.timestamp())
            val = _num(tick.get("openInterestValue"))
            if val is not None:
                y_features["open_interest_usd"] = val
                y_updates["open_interest_usd"] = int(now.timestamp())
        oi_rows = _rows(by_oi)
        if len(oi_rows) >= 2:
            vals = [_num(x.get("openInterest")) for x in oi_rows]
            if all(v is not None for v in vals) and vals[-2] != 0:
                y_features["open_interest_change_pct"] = (vals[-1] / vals[-2] - 1) * 100
        ratio_rows = _rows(by_ls)
        if ratio_rows:
            converted = []
            for row in ratio_rows:
                long_ratio, short_ratio = _num(row.get("buyRatio")), _num(row.get("sellRatio"))
                if long_ratio is not None and short_ratio not in (None, 0):
                    converted.append({"t": int((_num(row.get("timestamp")) or 0) / 1000),
                                      "r": long_ratio / short_ratio,
                                      "l": long_ratio * 100, "s": short_ratio * 100})
            if converted:
                y_hist["long_short_ratio_history_4h"] = converted
        venues.append({"exchange": "BYBIT", "symbol": symbol, "features": y_features,
                       "histories": y_hist, "source_updates": y_updates})
        # Binance is preferred when it has an observation; otherwise Bybit.
        primary = next((v for v in venues if v["features"]), venues[0])
        output["assets"][asset] = {
            "asset": asset, "available": any(v["features"] or v["histories"] for v in venues),
            "symbol": primary["symbol"], "exchange": primary["exchange"],
            "features": primary["features"], "histories": primary["histories"],
            "source_updates": primary["source_updates"], "venues": venues,
            "unavailable": errors,
            "limitations": ["Binance and Bybit venue observations are separate, not a whole-market aggregate.",
                            "Long/short ratios are venue-specific account/taker proxies and are not comparable without checking provider definitions.",
                            "Liquidation history is not supplied by these free endpoints.",
                            "Public endpoints are rate-limited; stale or missing values must remain unavailable."]
        }
    return output
