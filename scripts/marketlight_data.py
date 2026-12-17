"""Marketlight free public derivatives fallback for BTC/ETH/SOL.

Read-only, keyless endpoints under CC BY 4.0. Attribute Marketlight in the UI.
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
    request = Request(url, headers=headers or {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def _get(path: str, params: dict[str, Any], transport: Callable[..., Any]) -> Any:
    url = f"{BASE_URL}{path}" + (f"?{urlencode(params)}" if params else "")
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

def _get_external(url: str, transport: Callable[..., Any]) -> dict[str, Any]:
    """Fetch an independent public JSON endpoint using the injected transport."""
    try:
        payload = transport(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}, timeout=15.0)
    except TypeError:
        payload = transport(url)
    if not isinstance(payload, dict):
        raise ValueError("External response is not a JSON object")
    if payload.get("code") not in (None, 0, "0"):
        raise ValueError(f"External provider code {payload.get('code')}: {payload.get('msg', 'request failed')}")
    return payload


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None

def _rows(value: Any) -> list[dict[str, Any]]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []

def _exchange_map(rows: Any) -> dict[str, dict[str, Any]]:
    return {str(row.get("exchange") or "unknown").lower(): row for row in _rows(rows)}

def fetch_marketlight_snapshots(transport: Callable[..., Any] = _http_get) -> dict[str, Any]:
    result: dict[str, Any] = {
        "provider": "Marketlight Free API", "configured": True, "read_only": True,
        "license": "CC BY 4.0", "attribution": "Data: Marketlight (marketlight.ai), CC BY 4.0",
        "assets": {}, "unavailable": {}, "request_count": 0,
        "limitations": [
            "Free API data is licensed CC BY 4.0; attribution and a link to marketlight.ai are required.",
            "Open interest covers linear perpetuals on seven exchanges; inverse contracts, dated futures, options and CME are excluded.",
            "Long/short ratios count trader accounts, not position size; MEXC and Hyperliquid do not publish this metric.",
            "Liquidations aggregate the exchanges covered by Marketlight; this is not a complete census of every venue.",
            "No exchange-wallet netflow or whale-transfer feed is supplied by this adapter."
        ]
    }
    for asset in ASSETS:
        result["assets"][asset] = {
            "asset": asset, "available": False,
            "liquidations_4h": None, "open_interest": None,
            "funding": None, "long_short": None, "unavailable": {}
        }

    # Liquidations: one request for all three assets.
    try:
        summary = _get("/bt/api/public/liquidations/summary", {"hours": 4}, transport)
        result["request_count"] += 1
        result["liquidations_window"] = {
            "from_ms": summary.get("fromMs"), "to_ms": summary.get("toMs"),
            "source": "Marketlight liquidation summary, rolling 4h",
        }
        for row in _rows(summary.get("bySymbol")):
            symbol = str(row.get("symbol") or row.get("coin") or "").upper()
            asset = next((a for a in ASSETS if symbol in (a, a + "USDT")), None)
            if not asset:
                continue
            long_usd = _number(row.get("long"))
            short_usd = _number(row.get("short"))
            if long_usd is None: long_usd = _number(row.get("longUsd"))
            if short_usd is None: short_usd = _number(row.get("shortUsd"))
            if long_usd is not None and short_usd is not None and min(long_usd, short_usd) >= 0:
                result["assets"][asset]["liquidations_4h"] = {
                    "long_usd": long_usd, "short_usd": short_usd,
                    "total_usd": long_usd + short_usd,
                    "source": "Marketlight Free API · aggregated covered exchanges",
                    "from_ms": summary.get("fromMs"), "to_ms": summary.get("toMs"), "units": "USD"
                }
    except Exception as exc:
        result["unavailable"]["liquidations_4h"] = str(exc)
        for asset in ASSETS:
            result["assets"][asset]["unavailable"]["liquidations_4h"] = str(exc)

    # Derivatives endpoint returns exchange-level USD OI and funding for one asset.
    for asset in ASSETS:
        try:
            derivatives = _get("/api/public/derivatives", {"base": asset}, transport)
            result["request_count"] += 1
            oi = derivatives.get("oi") if isinstance(derivatives.get("oi"), dict) else {}
            funding = derivatives.get("funding") if isinstance(derivatives.get("funding"), dict) else {}
            oi_rows = []
            for row in _rows(oi.get("byExchange")):
                usd = _number(row.get("usd"))
                if usd is None or usd < 0:
                    continue
                oi_rows.append({
                    "exchange": str(row.get("exchange") or "unknown"),
                    "symbol": row.get("symbol"), "usd": usd,
                    "change1h": _number(row.get("change1h")),
                    "change4h": _number(row.get("change4h")),
                    "change24h": _number(row.get("change24h")),
                    "as_of_ms": _number(row.get("asOfMs"))
                })
            funding_rows = []
            for row in _rows(funding.get("byExchange")):
                rate = _number(row.get("rate"))
                if rate is None:
                    continue
                funding_rows.append({
                    "exchange": str(row.get("exchange") or "unknown"),
                    "symbol": row.get("symbol"), "rate": rate,
                    "interval_hours": _number(row.get("intervalHours")),
                    "next_funding_ms": _number(row.get("nextFundingMs")),
                    "rate_ms": _number(row.get("rateMs")),
                    "predicted": _number(row.get("predicted")),
                    "avg24h": _number(row.get("avg24h")),
                    "avg7d": _number(row.get("avg7d")),
                    "avg30d": _number(row.get("avg30d"))
                })
            result["assets"][asset]["open_interest"] = {
                "total_usd": _number(oi.get("total")),
                "change1h": _number(oi.get("change1h")),
                "change4h": _number(oi.get("change4h")),
                "change24h": _number(oi.get("change24h")),
                "as_of_ms": _number(oi.get("asOfMs")),
                "by_exchange": oi_rows, "units": "USD"
            } if oi_rows else None
            result["assets"][asset]["funding"] = {
                "updated_ms": _number(derivatives.get("updatedMs")),
                "by_exchange": funding_rows,
                "rate_units": "fraction per exchange payment interval"
            } if funding_rows else None
            if not oi_rows: result["assets"][asset]["unavailable"]["open_interest"] = "No valid exchange-level OI rows returned."
            if not funding_rows: result["assets"][asset]["unavailable"]["funding"] = "No valid exchange-level funding rows returned."
        except Exception as exc:
            result["assets"][asset]["unavailable"]["derivatives"] = str(exc)

    # One all-coins request for account long/short ratios.
    try:
        ls_payload = _get("/bt/api/public/long-short", {}, transport)
        result["request_count"] += 1
        bases = ls_payload.get("bases") if isinstance(ls_payload.get("bases"), dict) else {}
        for asset in ASSETS:
            data = bases.get(asset) if isinstance(bases.get(asset), dict) else {}
            rows = []
            for row in _rows(data.get("byExchange")):
                ratio = _number(row.get("ratio"))
                long_pct = _number(row.get("longPct"))
                if ratio is None or ratio <= 0:
                    continue
                rows.append({
                    "exchange": str(row.get("exchange") or "unknown"),
                    "symbol": row.get("symbol"), "ratio": ratio,
                    "long_pct": long_pct,
                    "timestamp_ms": _number(row.get("t")),
                    "change24h": _number(row.get("change24h"))
                })
            result["assets"][asset]["long_short"] = {
                "updated_ms": _number(data.get("updatedMs") or ls_payload.get("updatedMs")),
                "average": data.get("avg") if isinstance(data.get("avg"), dict) else None,
                "by_exchange": rows,
                "measure": "trader account ratio, not position size"
            } if rows else None
            if not rows:
                result["assets"][asset]["unavailable"]["long_short"] = "No current account-ratio rows returned for this asset."
    except Exception as exc:
        result["unavailable"]["long_short"] = str(exc)
        for asset in ASSETS:
            result["assets"][asset]["unavailable"]["long_short"] = str(exc)

    # Independent OKX public account-ratio fallback. The ratio is long
    # accounts / short accounts, not position size; retain the venue label.
    for asset in ASSETS:
        row = result["assets"][asset]
        if row.get("long_short") and row["long_short"].get("by_exchange"):
            continue
        try:
            ratio_url = "https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio?" + urlencode({"ccy": asset, "period": "1H"})
            ratio_payload = _get_external(ratio_url, transport)
            result["request_count"] += 1
            data = ratio_payload.get("data")
            latest = data[0] if isinstance(data, list) and data else None
            if isinstance(latest, list) and len(latest) >= 2:
                ts, ratio = _number(latest[0]), _number(latest[1])
            elif isinstance(latest, dict):
                ts, ratio = _number(latest.get("ts")), _number(latest.get("ratio"))
            else:
                ts, ratio = None, None
            age_ms = (__import__("time").time() * 1000 - ts) if ts is not None else None
            if ratio is not None and ratio > 0 and (age_ms is None or 0 <= age_ms <= 6 * 60 * 60 * 1000):
                row["long_short"] = {
                    "updated_ms": ts,
                    "by_exchange": [{
                        "exchange": "okx", "symbol": asset + "-USDT-SWAP",
                        "ratio": ratio, "long_pct": ratio / (1 + ratio) * 100,
                        "timestamp_ms": ts, "change24h": None
                    }],
                    "measure": "OKX net-long account count / net-short account count; not position size"
                }
                row["unavailable"].pop("long_short", None)
            else:
                row["unavailable"]["long_short"] = "Marketlight and OKX returned no fresh valid account-ratio observation."
        except Exception as exc:
            row["unavailable"]["long_short"] = "Marketlight empty; OKX fallback: " + str(exc)

    if all((result["assets"][asset].get("long_short") or {}).get("by_exchange") for asset in ASSETS):
        result["unavailable"].pop("long_short", None)

    for asset in ASSETS:
        row = result["assets"][asset]
        row["available"] = any(row.get(key) for key in ("liquidations_4h", "open_interest", "funding", "long_short"))
    return result
