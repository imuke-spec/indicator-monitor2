"""Keyless public funding-rate and open-interest fallback for BTC/ETH/SOL.

Used when Binance futures is geo-blocked (HTTP 451) and Coinalyze is
rate-limited (HTTP 429) on the GitHub runner. Venues are tried in order
(OKX, Hyperliquid, Bybit); each metric is taken from the first venue that
returned a usable value and the venue is recorded next to it. Nothing is
estimated or zero-filled: a missing value stays missing. Read-only.
"""
from __future__ import annotations
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ASSETS = ("BTC", "ETH", "SOL")
USER_AGENT = "IndicatorMonitor2/1.0 (+https://github.com/imuke-spec/indicator-monitor2)"
VENUE_ORDER = ("OKX", "Hyperliquid", "Bybit")
RETRY_DELAYS = (2.0, 5.0)
_sleep: Callable[[float], None] = time.sleep


def _http(url: str, body: dict | None = None, timeout: float = 15.0) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if data is not None:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data=data, headers=headers), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _call(transport: Callable[..., Any], url: str, body: dict | None = None) -> Any:
    """Call the transport, retrying a few times with backoff on HTTP 429."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return transport(url, body)
        except HTTPError as exc:
            if exc.code != 429 or attempt >= len(RETRY_DELAYS):
                raise
            _sleep(RETRY_DELAYS[attempt])


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def _okx(asset: str, transport: Callable[..., Any]) -> dict[str, Any]:
    inst = f"{asset}-USDT-SWAP"
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    try:
        row = _call(transport, f"https://www.okx.com/api/v5/public/funding-rate?instId={inst}")["data"][0]
        rate = _num(row.get("fundingRate"))
        f, n = _num(row.get("fundingTime")), _num(row.get("nextFundingTime"))
        if rate is not None:
            out["funding_rate_pct"] = rate * 100
            out["funding_interval_hours"] = round((n - f) / 3_600_000, 2) if f and n and n > f else None
            out["funding_observed_ms"] = _num(row.get("ts"))
    except Exception as exc:
        errors["funding"] = f"{type(exc).__name__}: {exc}"
    try:
        row = _call(transport, f"https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId={inst}")["data"][0]
        oi = _num(row.get("oiUsd"))
        if oi is not None:
            out["open_interest_usd"] = oi
            out["open_interest_observed_ms"] = _num(row.get("ts"))
    except Exception as exc:
        errors["open_interest"] = f"{type(exc).__name__}: {exc}"
    return {"values": out, "errors": errors}


def _hyperliquid_all(transport: Callable[..., Any]) -> dict[str, dict[str, Any]]:
    payload = _call(transport, "https://api.hyperliquid.xyz/info", {"type": "metaAndAssetCtxs"})
    meta, ctxs = payload[0], payload[1]
    return {u["name"]: ctxs[i] for i, u in enumerate(meta["universe"]) if u.get("name") in ASSETS and i < len(ctxs)}


def _hyperliquid(asset: str, transport: Callable[..., Any], cache: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    try:
        if "hl" not in cache:
            cache["hl"] = _hyperliquid_all(transport)
        ctx = cache["hl"].get(asset)
        if not ctx:
            raise ValueError("asset not listed")
        rate = _num(ctx.get("funding"))
        if rate is not None:
            out["funding_rate_pct"] = rate * 100
            out["funding_interval_hours"] = 1
        oi_coins, mark = _num(ctx.get("openInterest")), _num(ctx.get("markPx"))
        if oi_coins is not None and mark is not None:
            out["open_interest_usd"] = oi_coins * mark
    except Exception as exc:
        errors["all"] = f"{type(exc).__name__}: {exc}"
    return {"values": out, "errors": errors}


def _bybit(asset: str, transport: Callable[..., Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    try:
        payload = _call(transport, f"https://api.bybit.com/v5/market/tickers?category=linear&symbol={asset}USDT")
        row = payload["result"]["list"][0]
        rate = _num(row.get("fundingRate"))
        if rate is not None:
            out["funding_rate_pct"] = rate * 100
            out["funding_interval_hours"] = _num(row.get("fundingIntervalHour"))
        oi = _num(row.get("openInterestValue"))
        if oi is not None:
            out["open_interest_usd"] = oi
    except Exception as exc:
        errors["all"] = f"{type(exc).__name__}: {exc}"
    return {"values": out, "errors": errors}


def fetch_derivatives_fallback(now_utc: str | None = None,
                               transport: Callable[..., Any] = _http) -> dict[str, Any]:
    now_utc = now_utc or datetime.now(timezone.utc).isoformat()
    cache: dict[str, Any] = {}
    result: dict[str, Any] = {
        "provider": "Public perpetual venues (OKX, Hyperliquid, Bybit)", "generated_at_utc": now_utc,
        "read_only": True, "venue_order": list(VENUE_ORDER), "assets": {},
        "limitations": [
            "Each value comes from one named venue's perpetual contract, not a whole-market aggregate.",
            "Funding is per the venue's own interval; compare only like-for-like.",
            "Used only when Binance futures and Coinalyze do not supply the value.",
        ],
    }
    for asset in ASSETS:
        per_venue = {
            "OKX": _okx(asset, transport),
            "Hyperliquid": _hyperliquid(asset, transport, cache),
            "Bybit": _bybit(asset, transport),
        }
        row: dict[str, Any] = {"asset": asset, "funding": None, "open_interest": None, "unavailable": {}}
        for venue in VENUE_ORDER:
            vals = per_venue[venue]["values"]
            if row["funding"] is None and vals.get("funding_rate_pct") is not None:
                row["funding"] = {"venue": venue, "rate_pct": vals["funding_rate_pct"],
                                  "interval_hours": vals.get("funding_interval_hours"),
                                  "observed_ms": vals.get("funding_observed_ms")}
            if row["open_interest"] is None and vals.get("open_interest_usd") is not None:
                row["open_interest"] = {"venue": venue, "usd": vals["open_interest_usd"],
                                        "observed_ms": vals.get("open_interest_observed_ms")}
        for venue in VENUE_ORDER:
            if per_venue[venue]["errors"]:
                row["unavailable"][venue] = "; ".join(f"{k}: {v}" for k, v in per_venue[venue]["errors"].items())
        if row["funding"] is not None and row["open_interest"] is not None:
            row["unavailable"] = {}  # something served both; don't surface noise from skipped venues
        result["assets"][asset] = row
    return result
