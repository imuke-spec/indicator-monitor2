"""Read-only Blockmetric market, liquidation and movement enrichment.

The public trial is limited to 25 requests/day per IP. This adapter makes
three requests per scheduled scan and records provider timestamps/coverage.
No wallet addresses are published and no provider data votes in strategy
scores until field semantics and historical coverage are validated.
"""
from __future__ import annotations
import json, os
from datetime import datetime, timezone, timedelta
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ASSETS = ("BTC", "ETH", "SOL")
ALIASES = {"BTC": {"BTC", "WBTC"}, "ETH": {"ETH", "WETH"}, "SOL": {"SOL", "WSOL"}}
BASE_URL = "https://api.blockmetric.io/v1"

def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _http_get(url: str, headers: dict[str, str], timeout: float = 15.0) -> Any:
    request = Request(url, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def _request(path: str, params: dict[str, Any], transport: Callable[..., Any], api_key: str) -> tuple[Any, dict[str, Any]]:
    url = f"{BASE_URL}{path}?{urlencode(params)}"
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    try:
        payload = transport(url, headers=headers, timeout=15.0)
    except TypeError:
        payload = transport(url)
    if not isinstance(payload, dict):
        raise ValueError("Blockmetric response is not a JSON object")
    if isinstance(payload.get("error"), dict):
        error = payload["error"]
        code = str(error.get("code") or "provider_error")
        message = str(error.get("message") or "Unspecified provider error")
        raise ValueError(f"Blockmetric {code}: {message[:180]}")
    if "data" not in payload or not isinstance(payload.get("meta"), dict):
        raise ValueError("Blockmetric response is missing data/meta envelope")
    return payload["data"], payload["meta"]

def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number

def _meta_stamp(meta: dict[str, Any]) -> str | None:
    value = meta.get("updatedAt")
    return value if isinstance(value, str) and value else None

def fetch_blockmetric_snapshots(now_utc: str | None = None, transport: Callable[..., Any] = _http_get,
                                api_key: str | None = None, allow_public_display: bool | None = None) -> dict[str, Any]:
    """Fetch Blockmetric only with an API key explicitly licensed for public display."""
    now_utc = now_utc or _utc_now()
    api_key = api_key if api_key is not None else os.getenv("BLOCKMETRIC_API_KEY")
    if allow_public_display is None:
        allow_public_display = os.getenv("BLOCKMETRIC_PUBLIC_DISPLAY_ALLOWED", "").lower() == "true"
    if not api_key or not allow_public_display:
        reason = ("BLOCKMETRIC_API_KEY is not configured." if not api_key else
                  "Blockmetric data is disabled until a licence permitting public display is confirmed and BLOCKMETRIC_PUBLIC_DISPLAY_ALLOWED=true is set.")
        return {"provider": "Blockmetric API v1", "generated_at_utc": now_utc,
            "configured": bool(api_key), "access_mode": "disabled", "request_count": 0,
            "endpoint_metadata": {}, "unavailable": {"provider": reason},
            "assets": {asset: {"asset": asset, "configured": bool(api_key), "features": {},
                "screener": None, "liquidation_summary_24h": None,
                "movement_summary_24h": {"items": []}, "unavailable": {"provider": reason}}
                for asset in ASSETS}, "read_only": True,
            "license_note": "No provider data fetched or published."}
    unavailable: dict[str, str] = {}
    endpoint_meta: dict[str, Any] = {}
    screener_by_asset: dict[str, dict[str, Any]] = {}
    liquidation_by_asset: dict[str, dict[str, Any]] = {}
    movement_rows: list[dict[str, Any]] = []

    try:
        rows, meta = _request("/screener", {"limit": 500, "fields":
            "coin,mark,change1h,change24h,oiUsd,oiChange1h,oiChange24h,fundingApr,fundingPredApr,lsHl,lsBinanceTop,liq24hUsd,liq24hLongUsd,liq24hShortUsd,clusterDistance,clusterUsd,clusterSide,rsi1h,rsi4h,vol24h"}, transport, api_key)
        if not isinstance(rows, list):
            raise ValueError("Blockmetric screener data is not a list")
        endpoint_meta["screener"] = {"updated_at_utc": _meta_stamp(meta), "source": meta.get("source"),
            "warnings": meta.get("warnings", []), "restricted": meta.get("restricted", [])}
        for row in rows:
            if isinstance(row, dict) and str(row.get("coin", "")).upper() in ASSETS:
                screener_by_asset[str(row["coin"]).upper()] = row
    except Exception as exc:
        unavailable["screener"] = str(exc)

    try:
        data, meta = _request("/liquidations/summary", {"hours": 24}, transport, api_key)
        if not isinstance(data, dict):
            raise ValueError("Blockmetric liquidation summary data is not an object")
        endpoint_meta["liquidations_24h"] = {"updated_at_utc": _meta_stamp(meta) or data.get("updatedAt"),
            "source": meta.get("source"), "sources": meta.get("sources", []),
            "warnings": meta.get("warnings", []), "restricted": meta.get("restricted", []),
            "covered_since_utc": data.get("coveredSince"), "offline_minutes": data.get("offlineMinutes", 0)}
        for row in data.get("byCoin", []):
            if isinstance(row, dict) and str(row.get("coin", "")).upper() in ASSETS:
                liquidation_by_asset[str(row["coin"]).upper()] = row
    except Exception as exc:
        unavailable["liquidations_24h"] = str(exc)

    try:
        now_dt = datetime.fromisoformat(now_utc.replace("Z", "+00:00"))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        from_utc = (now_dt - timedelta(hours=24)).astimezone(timezone.utc).isoformat()
        to_utc = now_dt.astimezone(timezone.utc).isoformat()
        rows, meta = _request("/movements", {"minUsd": 1000000, "limit": 200,
            "from": from_utc, "to": to_utc,
            "fields": "id,ts,type,chain,asset,amount,usd,priceSource,title,context"}, transport, api_key)
        if not isinstance(rows, list):
            raise ValueError("Blockmetric movements data is not a list")
        endpoint_meta["movements"] = {"updated_at_utc": _meta_stamp(meta), "source": meta.get("source"),
            "warnings": meta.get("warnings", []), "restricted": meta.get("restricted", []),
            "returned_rows": len(rows)}
        movement_rows = [row for row in rows if isinstance(row, dict)]
    except Exception as exc:
        unavailable["movements"] = str(exc)

    assets: dict[str, Any] = {}
    for asset in ASSETS:
        screen, liq = screener_by_asset.get(asset), liquidation_by_asset.get(asset)
        movements = [row for row in movement_rows if str(row.get("asset", "")).upper() in ALIASES[asset]]
        exchange_in = sum((_finite(row.get("usd")) or 0.0) for row in movements if row.get("type") == "exchange_in")
        exchange_out = sum((_finite(row.get("usd")) or 0.0) for row in movements if row.get("type") == "exchange_out")
        clean_movements = [{
            "timestamp_utc": row.get("ts"), "type": row.get("type"), "asset": row.get("asset"),
            "usd": _finite(row.get("usd")), "chain": row.get("chain"),
            "title": str(row.get("title") or "")[:240], "price_source": row.get("priceSource")
        } for row in movements[:20]]
        features: dict[str, float] = {}
        if screen:
            for field in ("mark", "change1h", "change24h", "oiUsd", "oiChange1h", "oiChange24h",
                "fundingApr", "fundingPredApr", "lsHl", "lsBinanceTop", "liq24hUsd",
                "liq24hLongUsd", "liq24hShortUsd", "clusterDistance", "clusterUsd", "rsi1h", "rsi4h", "vol24h"):
                value = _finite(screen.get(field))
                if value is not None:
                    features[field] = value
        if liq:
            for field in ("longUsd", "shortUsd", "count"):
                value = _finite(liq.get(field))
                if value is not None:
                    features[f"summary_{field}"] = value
        asset_unavailable = {}
        if screen is None and "screener" in unavailable: asset_unavailable["screener"] = unavailable["screener"]
        if liq is None and "liquidations_24h" in unavailable: asset_unavailable["liquidations_24h"] = unavailable["liquidations_24h"]
        if "movements" in unavailable: asset_unavailable["movements"] = unavailable["movements"]
        assets[asset] = {
            "asset": asset, "configured": True, "features": features, "screener": screen,
            "liquidation_summary_24h": liq,
            "movement_summary_24h": {
                "large_movement_count_returned": len(movements),
                "labelled_exchange_inflow_usd": exchange_in,
                "labelled_exchange_outflow_usd": exchange_out,
                "net_labelled_exchange_flow_usd": exchange_in - exchange_out, "items": clean_movements},
            "unavailable": asset_unavailable,
            "limitations": [
                "Screener positioning and open interest are provider aggregates across enabled venues; coverage and venue exclusions are in endpoint metadata.",
                "Liquidation summary may omit withheld exchanges and has explicit coverage/offline metadata; it is not a complete market census.",
                "Movement feed is a sampled large-movement feed, not a complete chain ledger; exchange labels are only those sourced by the provider.",
                "Exchange inflow/outflow is not proof of buying or selling intent.",
                "Blockmetric data is kept separate from strategy scores pending live validation and historical coverage checks."
            ]}
    return {"provider": "Blockmetric API v1", "generated_at_utc": now_utc, "configured": True,
        "access_mode": "authenticated API key; public-display permission asserted by deployment configuration", "request_count": 3, "endpoint_metadata": endpoint_meta,
        "unavailable": unavailable, "assets": assets, "read_only": True,
        "attribution": "Data by Blockmetric · Source: Blockmetric Research",
        "attribution_url": "https://blockmetric.io/",
        "license_note": "Public display is enabled only when the deployment explicitly asserts a licence that permits it; attribution is required."}
