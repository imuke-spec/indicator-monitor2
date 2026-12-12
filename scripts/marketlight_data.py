"""Marketlight free public data fallback for BTC/ETH/SOL.

Free API is keyless and CC BY 4.0. Read-only. Liquidations are market-wide
provider aggregates across covered venues; no on-chain flow is inferred.
"""
from __future__ import annotations
import json
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ASSETS = ("BTC", "ETH", "SOL")
BASE_URL = "https://marketlight.ai"
USER_AGENT = "IndicatorMonitor2/1.0 (+https://github.com/imuke-spec/indicator-monitor2)"

def _http_get(url: str, headers: dict[str, str] | None = None, timeout: float = 15.0) -> Any:
    request = Request(url, headers=headers or {"Accept": "application/json", "User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def _get(path: str, params: dict[str, Any], transport: Callable[..., Any]) -> Any:
    url = f"{BASE_URL}{path}?{urlencode(params)}"
    try:
        try:
            payload = transport(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}, timeout=15.0)
        except TypeError:
            payload = transport(url)
    except HTTPError as exc:
        raise ValueError(f"Marketlight HTTP {exc.code}: {exc.reason}") from None
    except URLError as exc:
        raise ValueError(f"Marketlight network error: {exc.reason}") from None
    if not isinstance(payload, dict):
        raise ValueError("Marketlight response is not a JSON object")
    if payload.get("error"):
        raise ValueError(f"Marketlight {payload.get('error')}: {payload.get('message', 'provider error')}")
    return payload

def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None

def fetch_marketlight_snapshots(transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    result: dict[str, Any] = {
        "provider": "Marketlight Free API", "configured": True, "read_only": True,
        "license": "CC BY 4.0", "attribution": "Data: Marketlight (marketlight.ai), CC BY 4.0",
        "assets": {}, "unavailable": {}, "request_count": 0,
        "limitations": [
            "Free API data is licensed CC BY 4.0; attribution and a link to marketlight.ai are required.",
            "Liquidations are provider aggregates over covered venues, not a complete census of every exchange.",
            "No exchange-wallet netflow or whale-transfer feed is supplied by this adapter."
        ]
    }
    liquidation_rows: dict[str, dict[str, Any]] = {}
    try:
        summary = _get("/bt/api/public/liquidations/summary", {"hours": 4}, transport)
        result["request_count"] += 1
        result["liquidations_window"] = {
            "from_ms": summary.get("fromMs"), "to_ms": summary.get("toMs"),
            "source": "Marketlight liquidation summary, rolling 4h",
        }
        data = summary.get("bySymbol")
        if isinstance(data, list):
            for row in data:
                if isinstance(row, dict):
                    symbol = str(row.get("symbol") or row.get("coin") or "").upper()
                    for asset in ASSETS:
                        if symbol in (asset, asset + "USDT"):
                            liquidation_rows[asset] = row
    except Exception as exc:
        result["unavailable"]["liquidations_4h"] = str(exc)
    for asset in ASSETS:
        row = liquidation_rows.get(asset)
        long_value = _number(row.get("long")) if row else None
        short_value = _number(row.get("short")) if row else None
        # Some API builds may return longUsd/shortUsd; accept only documented USD values.
        if row and long_value is None:
            long_value = _number(row.get("longUsd"))
        if row and short_value is None:
            short_value = _number(row.get("shortUsd"))
        available = long_value is not None and short_value is not None and min(long_value, short_value) >= 0
        result["assets"][asset] = {
            "asset": asset, "available": available,
            "liquidations_4h": ({
                "long_usd": long_value, "short_usd": short_value,
                "total_usd": long_value + short_value,
                "source": "Marketlight Free API · aggregated covered exchanges",
                "from_ms": result.get("liquidations_window", {}).get("from_ms"),
                "to_ms": result.get("liquidations_window", {}).get("to_ms"),
                "units": "USD"
            } if available else None),
            "unavailable": ({} if available else {
                "liquidations_4h": result["unavailable"].get(
                    "liquidations_4h", "No BTC/ETH/SOL liquidation row in Marketlight 4h response."
                )
            })
        }
    return result
