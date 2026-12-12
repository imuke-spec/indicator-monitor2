"""Read-only public Binance market-data adapters for BTC, ETH and SOL.

No credentials, account access, orders, or wallet operations are used.
Every published feature carries source, observation time, units and freshness.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ASSETS = ("BTC", "ETH", "SOL")
SYMBOLS = {asset: f"{asset}USDT" for asset in ASSETS}
SPOT_BASE = "https://data-api.binance.vision"
FUTURES_BASE = "https://fapi.binance.com"


def _utc(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).isoformat()


def _http_get(url: str, timeout: float = 12.0) -> Any:
    request = Request(url, headers={
        "User-Agent": "indicator-monitor2/1.0",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _get(base: str, path: str, params: dict[str, Any],
         transport: Callable[..., Any]) -> Any:
    url = f"{base}{path}?{urlencode(params)}"
    try:
        return transport(url, timeout=12.0)
    except TypeError:
        # Convenient support for simple one-argument test transports.
        return transport(url)


def _observation(value: float, source: str, observed_ms: int,
                 now_ms: int, max_age_ms: int, units: str) -> dict[str, Any]:
    age = max(0, now_ms - observed_ms)
    return {
        "value": value,
        "source": source,
        "observed_at_utc": _utc(observed_ms),
        "age_seconds": round(age / 1000, 1),
        "stale": age > max_age_ms,
        "units": units,
    }


def fetch_asset_snapshot(asset: str, now_ms: int | None = None,
                         transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    """Fetch 24h spot taker imbalance, funding and 4h open-interest change."""
    if asset not in SYMBOLS:
        raise ValueError(f"Unsupported asset: {asset}")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    symbol = SYMBOLS[asset]
    observations: dict[str, Any] = {}
    unavailable: dict[str, str] = {}

    # Spot 4h candles: use completed bars only. Binance kline indices are
    # documented; taker-buy base volume is field 9 and total base volume 5.
    try:
        rows = _get(SPOT_BASE, "/api/v3/klines",
                    {"symbol": symbol, "interval": "4h", "limit": 8}, transport)
        if not isinstance(rows, list):
            raise ValueError("Unexpected spot kline response")
        completed = [r for r in rows if isinstance(r, list) and len(r) >= 11
                     and int(r[6]) < now_ms]
        if len(completed) < 2:
            raise ValueError("Fewer than two completed 4h spot candles")
        window = completed[-6:]
        total_volume = sum(float(r[5]) for r in window)
        taker_buy = sum(float(r[9]) for r in window)
        if total_volume <= 0 or not 0 <= taker_buy <= total_volume:
            raise ValueError("Invalid spot volume values")
        imbalance_pct = ((2 * taker_buy - total_volume) / total_volume) * 100
        close_ms = int(window[-1][6])
        observations["spot_taker_imbalance_pct"] = _observation(
            round(imbalance_pct, 4), "Binance Spot klines (last 24h, completed 4h bars)",
            close_ms, now_ms, 5 * 60 * 60 * 1000, "% of base volume"
        )
    except Exception as exc:
        unavailable["spot_taker_imbalance_pct"] = str(exc)

    # Current perpetual funding rate. Binance returns a fractional rate;
    # convert to percentage points, not a decimal fraction.
    try:
        row = _get(FUTURES_BASE, "/fapi/v1/premiumIndex",
                   {"symbol": symbol}, transport)
        if not isinstance(row, dict) or "lastFundingRate" not in row:
            raise ValueError("Unexpected premiumIndex response")
        observed_ms = int(row.get("time") or now_ms)
        observations["funding_rate_pct"] = _observation(
            round(float(row["lastFundingRate"]) * 100, 6),
            "Binance USD-M Futures premiumIndex", observed_ms, now_ms,
            20 * 60 * 1000, "% per funding interval"
        )
        observations["next_funding_time_utc"] = _utc(int(row["nextFundingTime"]))
    except Exception as exc:
        unavailable["funding_rate_pct"] = str(exc)

    # 4h open-interest history. Only a one-month rolling history is available.
    try:
        rows = _get(FUTURES_BASE, "/futures/data/openInterestHist",
                    {"symbol": symbol, "period": "4h", "limit": 2}, transport)
        if not isinstance(rows, list) or len(rows) < 2:
            raise ValueError("Fewer than two 4h open-interest observations")
        previous, latest = rows[-2], rows[-1]
        old = float(previous["sumOpenInterestValue"])
        new = float(latest["sumOpenInterestValue"])
        if old <= 0 or new <= 0:
            raise ValueError("Invalid open-interest notional")
        change_pct = (new / old - 1) * 100
        observed_ms = int(latest["timestamp"])
        observations["open_interest_change_pct"] = _observation(
            round(change_pct, 4), "Binance USD-M Futures openInterestHist (4h)",
            observed_ms, now_ms, 5 * 60 * 60 * 1000, "% change in USDT notional"
        )
    except Exception as exc:
        unavailable["open_interest_change_pct"] = str(exc)

    # Stale observations are retained for diagnostics but not exposed as usable
    # features. This prevents old data from silently influencing strategy scores.
    features = {
        key: item["value"] for key, item in observations.items()
        if isinstance(item, dict) and not item.get("stale")
    }
    for key, item in observations.items():
        if isinstance(item, dict) and item.get("stale"):
            unavailable[key] = "Observation is stale; excluded from usable features."

    return {
        "asset": asset,
        "symbol": symbol,
        "generated_at_utc": _utc(now_ms),
        "features": features,
        "observations": observations,
        "unavailable": unavailable,
        "coverage": f"{len(features)}/3 public Binance feature families fresh",
        "limitations": [
            "Spot taker imbalance is an exchange-local aggressor-flow proxy, not whole-market CVD.",
            "Open interest is context, not directional evidence by itself.",
            "Exchange netflow, whale accumulation and liquidation totals are not supplied by this adapter.",
            "Funding is a snapshot; it is not a forecast of the next funding payment.",
        ],
    }


def fetch_market_snapshots(now_ms: int | None = None,
                           transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    """Return independent asset snapshots; one asset failure cannot erase others."""
    snapshots = {}
    for asset in ASSETS:
        try:
            snapshots[asset] = fetch_asset_snapshot(asset, now_ms, transport)
        except Exception as exc:
            snapshots[asset] = {
                "asset": asset, "symbol": SYMBOLS[asset],
                "generated_at_utc": _utc(int(time.time() * 1000) if now_ms is None else now_ms),
                "features": {}, "observations": {},
                "unavailable": {"asset": str(exc)}, "coverage": "0/3",
                "limitations": ["No usable market data returned."],
            }
    return {
        "generated_at_utc": _utc(int(time.time() * 1000) if now_ms is None else now_ms),
        "source": "Binance public Spot and USD-M Futures REST market data",
        "assets": snapshots,
        "read_only": True,
    }
