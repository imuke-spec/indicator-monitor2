"""Optional CoinGlass enrichment for liquidation, exchange-balance and whale context.

Requires COINGLASS_API_KEY. Read-only; no account trading permissions are used.
Exchange-balance endpoint is hourly and lacks a source timestamp, so retrieval
time is recorded separately and never presented as a precise observation time.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ASSETS = ("BTC", "ETH", "SOL")
BASE_URL = "https://open-api-v4.coinglass.com"
EXCHANGE_LABELS = (
    "binance", "coinbase", "kraken", "okx", "bybit", "kucoin",
    "gate.io", "gate", "bitfinex", "bitstamp", "gemini",
    "crypto.com", "upbit", "bithumb",
)
EXCHANGE_BALANCE_SUPPORTED = {"BTC", "ETH"}
TRANSFER_SYMBOLS = {
    "BTC": {"BTC"},
    "ETH": {"ETH", "WETH"},
    "SOL": {"SOL", "WSOL"},
}


def _utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def _http_get(url: str, headers: dict[str, str], timeout: float = 15.0) -> Any:
    request = Request(url, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _request(path: str, params: dict[str, Any], api_key: str,
             transport: Callable[..., Any]) -> list[dict[str, Any]]:
    url = f"{BASE_URL}{path}?{urlencode(params)}"
    try:
        try:
            payload = transport(url, headers={"CG-API-KEY": api_key, "Accept": "application/json"}, timeout=15.0)
        except TypeError:
            payload = transport(url)
    except HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
            detail = json.loads(body) if body else {}
        except (ValueError, json.JSONDecodeError):
            detail = {}
        message = detail.get("msg") or detail.get("message") or str(exc.reason)
        raise ValueError(f"CoinGlass HTTP {exc.code}: {message}") from None
    except URLError as exc:
        raise ValueError(f"CoinGlass network error: {exc.reason}") from None
    if not isinstance(payload, dict):
        raise ValueError("CoinGlass returned non-JSON or an unexpected response shape")
    if str(payload.get("code")) != "0":
        code = payload.get("code", "missing")
        message = payload.get("msg") or payload.get("message") or "no provider message"
        raise ValueError(f"CoinGlass API code {code}: {message}")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("CoinGlass response data is not a list")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("CoinGlass response contains an invalid row")
    return rows


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _exchange_label(value: Any) -> bool:
    label = str(value or "").strip().lower()
    return bool(label) and any(name in label for name in EXCHANGE_LABELS)


def fetch_asset_context(asset: str, api_key: str | None = None,
                        now_ms: int | None = None,
                        transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    if asset not in ASSETS:
        raise ValueError(f"Unsupported asset: {asset}")
    key = api_key if api_key is not None else os.getenv("COINGLASS_API_KEY")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not key:
        return {
            "asset": asset, "configured": False, "retrieved_at_utc": _utc(now_ms),
            "features": {}, "observations": {},
            "unavailable": {"provider": "COINGLASS_API_KEY is not configured."},
            "whale_transfers": [],
            "limitations": ["CoinGlass enrichment is disabled until an API key is configured."],
        }

    observations: dict[str, Any] = {}
    features: dict[str, float] = {}
    unavailable: dict[str, str] = {}
    transfers: list[dict[str, Any]] = []

    # Market-wide liquidations, recent 4h window. The API provides a snapshot
    # of the preceding period rather than a candle timestamp.
    try:
        rows = _request("/api/futures/liquidation/exchange-list",
                        {"symbol": asset, "range": "4h"}, key, transport)
        total = next((row for row in rows if str(row.get("exchange", "")).lower() == "all"), None)
        if total is None and rows:
            total = rows[0]
        if total is None:
            raise ValueError("No aggregate liquidation row returned")
        long_value = _number(total.get("longLiquidation_usd"))
        short_value = _number(total.get("shortLiquidation_usd"))
        if long_value is None or short_value is None or min(long_value, short_value) < 0:
            raise ValueError("Aggregate long/short liquidation fields are unavailable or invalid")
        features["long_liquidation_usd"] = long_value
        features["short_liquidation_usd"] = short_value
        observations["liquidations_4h"] = {
            "long_usd": long_value, "short_usd": short_value,
            "total_usd": long_value + short_value,
            "source": "CoinGlass liquidation exchange-list (All exchanges, 4h)",
            "retrieved_at_utc": _utc(now_ms),
            "timestamp_semantics": "retrieval time; API returns a rolling 4h aggregate",
            "units": "USD",
        }
    except Exception as exc:
        unavailable["liquidations_4h"] = str(exc)

    # Hourly exchange balances. Sum only provider-reported exchange rows.
    # This is a labelled-coverage subset, not the entire on-chain universe.
    try:
        if asset not in EXCHANGE_BALANCE_SUPPORTED:
            raise ValueError("CoinGlass exchange-balance documentation does not currently list SOL as a supported symbol.")
        rows = _request("/api/exchange/balance/list", {"symbol": asset}, key, transport)
        if not rows:
            raise ValueError("No exchange balance rows returned")
        changes = [_number(row.get("balance_change_1d")) for row in rows]
        if not changes or any(value is None for value in changes):
            raise ValueError("One or more exchange 1d balance changes are missing")
        total_change = sum(value for value in changes if value is not None)
        features["exchange_netflow_1d"] = total_change
        observations["exchange_balance_change_1d"] = {
            "net_change_coins": total_change,
            "exchange_count": len(rows),
            "exchanges": [str(row.get("exchange_name", "unknown")) for row in rows],
            "source": "CoinGlass exchange balance list",
            "retrieved_at_utc": _utc(now_ms),
            "timestamp_semantics": "retrieval time; source refresh cadence documented as hourly",
            "units": f"{asset}",
            "interpretation": "positive = provider-labelled exchange balances increased; negative = decreased",
        }
    except Exception as exc:
        unavailable["exchange_netflow_1d"] = str(exc)

    # Large transfers (>= $10m). Transfer direction is only attributed when
    # an endpoint label explicitly identifies a known exchange. Other wallet
    # movements are retained as unclassified, never presumed accumulation.
    try:
        rows = _request("/api/chain/v2/whale-transfer",
                        {"symbol": asset, "start_time": now_ms - 24 * 60 * 60 * 1000,
                         "end_time": now_ms}, key, transport)
        allowed = TRANSFER_SYMBOLS[asset]
        for row in rows:
            symbol = str(row.get("asset_symbol", "")).upper()
            amount = _number(row.get("amount_usd"))
            quantity = _number(row.get("asset_quantity"))
            block_time = _number(row.get("block_timestamp"))
            if symbol not in allowed or amount is None or quantity is None or block_time is None:
                continue
            sender, receiver = str(row.get("from", "")), str(row.get("to", ""))
            transfers.append({
                "asset_symbol": symbol, "amount_usd": amount,
                "asset_quantity": quantity, "from": sender, "to": receiver,
                "blockchain": str(row.get("blockchain_name", "")),
                "block_timestamp_utc": _utc(int(block_time * 1000)),
                "transaction_hash": str(row.get("transaction_hash", "")),
            })
        exchange_in = sum(x["amount_usd"] for x in transfers if _exchange_label(x["to"]) and not _exchange_label(x["from"]))
        exchange_out = sum(x["amount_usd"] for x in transfers if _exchange_label(x["from"]) and not _exchange_label(x["to"]))
        observations["whale_transfers_24h"] = {
            "count": len(transfers),
            "total_usd": sum(x["amount_usd"] for x in transfers),
            "labelled_exchange_inflow_usd": exchange_in,
            "labelled_exchange_outflow_usd": exchange_out,
            "unclassified_count": sum(
                1 for x in transfers
                if not _exchange_label(x["from"]) and not _exchange_label(x["to"])
            ),
            "source": "CoinGlass whale-transfer feed (>= $10m, asset-filtered)",
            "retrieved_at_utc": _utc(now_ms),
            "timestamp_semantics": "block timestamp retained per transfer; requested window is 24h",
            "units": "USD",
        }
        # Deliberately do not convert transfers to an accumulation score.
        # Exchange internal rebalancing and custodial movements can mimic flows.
    except Exception as exc:
        unavailable["whale_transfers_24h"] = str(exc)

    return {
        "asset": asset, "configured": True, "retrieved_at_utc": _utc(now_ms),
        "features": features, "observations": observations,
        "unavailable": unavailable, "whale_transfers": transfers[:20],
        "limitations": [
            "Exchange balance change sums only the provider's labelled exchange set; it is not total network netflow.",
            "Exchange balance endpoint refreshes hourly and does not return a source timestamp; retrieval time is not observation time.",
            "Large transfers are not proof of buying, selling or accumulation; internal exchange and custodian transfers can mislead.",
            "Only explicitly labelled exchange endpoints are classified as exchange inflow/outflow; unknown labels remain unclassified.",
            "Liquidations are a rolling 4h aggregate and do not identify the cause or exact price level of a squeeze.",
            "CoinGlass whale-transfer endpoint requires at least the Startup API plan; permission errors are surfaced per endpoint.",
        ],
    }


def fetch_coinglass_snapshots(api_key: str | None = None,
                              now_ms: int | None = None,
                              transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    assets = {}
    for asset in ASSETS:
        try:
            assets[asset] = fetch_asset_context(asset, api_key, now_ms, transport)
        except Exception as exc:
            assets[asset] = {
                "asset": asset, "configured": bool(api_key or os.getenv("COINGLASS_API_KEY")),
                "retrieved_at_utc": _utc(now_ms), "features": {}, "observations": {},
                "unavailable": {"asset": str(exc)}, "whale_transfers": [],
                "limitations": ["No usable CoinGlass enrichment returned."],
            }
    return {
        "provider": "CoinGlass public API v4",
        "generated_at_utc": _utc(now_ms),
        "configured": bool(api_key or os.getenv("COINGLASS_API_KEY")),
        "read_only": True, "assets": assets,
    }
