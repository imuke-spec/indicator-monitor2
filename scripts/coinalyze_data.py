"""Coinalyze read-only derivatives enrichment for BTC, ETH and SOL.

One selected perpetual market per asset is chosen from the live catalogue,
preferring Binance, Bybit, then OKX. Raw provider observations are kept out
of strategy scores until coverage and semantics are validated.
"""
from __future__ import annotations
import json, os, time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any, Callable

BASE_URL = "https://api.coinalyze.net/v1"
ASSETS = ("BTC", "ETH", "SOL")
EXCHANGE_PRIORITY = ("BINANCE", "BYBIT", "OKX")

def _http_get(url: str, headers: dict[str, str], timeout: float = 15.0) -> Any:
    req = Request(url, headers=headers)
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def _get(path: str, params: dict[str, Any], api_key: str, transport: Callable[..., Any]) -> Any:
    url = f"{BASE_URL}/{path}?{urlencode(params)}"
    payload = transport(url, headers={"api_key": api_key, "Accept": "application/json"}, timeout=15.0)
    if not isinstance(payload, (list, dict)):
        raise ValueError(f"Coinalyze {path}: unexpected response type")
    return payload

def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None

def _choose_markets(rows: Any, exchanges: Any = None) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("Coinalyze future-markets response is not a list")
    # future-markets uses compact exchange codes; resolve them via /exchanges.
    exchange_names = {}
    if isinstance(exchanges, list):
        exchange_names = {
            str(item.get("code", "")).upper(): str(item.get("name", "")).upper()
            for item in exchanges
            if isinstance(item, dict) and item.get("code") and item.get("name")
        }
    selected: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        asset = str(row.get("base_asset", "")).upper()
        code = str(row.get("exchange", "")).upper()
        exchange_name = exchange_names.get(code, code)
        if (asset in ASSETS and asset not in selected
            and exchange_name in EXCHANGE_PRIORITY
            and row.get("is_perpetual") is True
            and str(row.get("quote_asset", "")).upper() in ("USDT", "USDC")
            and str(row.get("margined", "")).upper() in ("STABLE", "USDT", "USDC")):
            selected[asset] = {**row, "exchange_code": code, "exchange": exchange_name}
    return selected
def _by_symbol(rows: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("Coinalyze endpoint response is not a list")
    return {str(row.get("symbol")): row for row in rows if isinstance(row, dict) and row.get("symbol")}

def fetch_coinalyze_snapshots(now_utc: str | None = None,
                               api_key: str | None = None,
                               transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    now_utc = now_utc or datetime.now(timezone.utc).isoformat()
    api_key = api_key if api_key is not None else os.getenv("COINALYZE_API_KEY")
    if not api_key:
        reason = "COINALYZE_API_KEY is not configured."
        return {"provider": "Coinalyze", "generated_at_utc": now_utc, "configured": False,
            "authenticated": False, "assets": {a: {"asset": a, "available": False,
            "unavailable": {"provider": reason}, "features": {}} for a in ASSETS},
            "unavailable": {"provider": reason}, "read_only": True}
    result: dict[str, Any] = {"provider": "Coinalyze", "generated_at_utc": now_utc,
        "configured": True, "authenticated": False, "read_only": True,
        "selected_market_policy": "One stable-margined perpetual per asset; Binance, then Bybit, then OKX.",
        "assets": {}, "unavailable": {}, "request_count": 0}
    endpoint_errors: dict[str, str] = {}
    try:
        exchanges = _get("exchanges", {}, api_key, transport)
        result["request_count"] += 1
        markets = _get("future-markets", {}, api_key, transport)
        result["request_count"] += 1
        selected = _choose_markets(markets, exchanges)
        result["authenticated"] = True
        result["market_catalogue_count"] = len(markets)
    except Exception as exc:
        result["unavailable"]["future_markets"] = str(exc)
        selected = {}
    symbols = [selected[a]["symbol"] for a in ASSETS if a in selected]
    def fetch(path: str, params: dict[str, Any]) -> dict[str, dict[str, Any]]:
        try:
            rows = _get(path, params, api_key, transport)
            result["request_count"] += 1
            return _by_symbol(rows)
        except Exception as exc:
            endpoint_errors[path] = str(exc)
            return {}
    now = datetime.fromisoformat(now_utc.replace("Z", "+00:00"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end_ts = int(now.timestamp())
    start_ts = int((now - timedelta(hours=24)).timestamp())
    joined = ",".join(symbols)
    if symbols:
        params = {"symbols": joined}
        oi = fetch("open-interest", {**params, "convert_to_usd": "true"})
        funding = fetch("funding-rate", params)
        predicted = fetch("predicted-funding-rate", params)
        hist_params = {**params, "interval": "4hour", "from": start_ts, "to": end_ts, "convert_to_usd": "true"}
        liqs = fetch("liquidation-history", hist_params)
        ls = fetch("long-short-ratio-history", {k:v for k,v in hist_params.items() if k != "convert_to_usd"})
    else:
        oi = funding = predicted = liqs = ls = {}
    for asset in ASSETS:
        market = selected.get(asset)
        symbol = market.get("symbol") if market else None
        features: dict[str, float] = {}
        histories: dict[str, Any] = {}
        source_updates: dict[str, Any] = {}
        for key, mapping in (("open_interest_usd", oi), ("funding_rate", funding), ("predicted_funding_rate", predicted)):
            row = mapping.get(symbol) if symbol else None
            if row:
                value = _finite(row.get("value"))
                if value is not None:
                    features[key] = value
                source_updates[key] = row.get("update")
        for key, mapping in (("liquidation_history_4h", liqs), ("long_short_ratio_history_4h", ls)):
            row = mapping.get(symbol) if symbol else None
            if row:
                histories[key] = row.get("history", [])
        for endpoint, error in endpoint_errors.items():
            result["assets"].setdefault(asset, {})
        result["assets"][asset] = {
            "asset": asset, "available": bool(market), "market": market,
            "symbol": symbol, "exchange": market.get("exchange") if market else None,
            "features": features, "histories": histories, "source_updates": source_updates,
            "unavailable": {
                **({"market": "No supported stable-margined perpetual found in Binance/Bybit/OKX catalogue."} if not market else {}),
                **{endpoint: error for endpoint, error in endpoint_errors.items()}
            },
            "limitations": [
                "One selected perpetual market per asset, not a whole-market aggregate.",
                "Open interest converted to USD where supported; funding rates retain provider units (decimal rate).",
                "Liquidation history fields and long/short ratio fields are preserved as supplied; do not assume venue-wide completeness.",
                "No Coinalyze fields are used in strategy scores until venue coverage and field semantics are validated."
            ]
        }
    result["unavailable"].update(endpoint_errors)
    result["attribution"] = "Data by Coinalyze · https://coinalyze.net/"
    return result
