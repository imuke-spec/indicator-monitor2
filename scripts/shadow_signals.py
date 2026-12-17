"""Conservative, shadow-only signal summaries from provider observations.

Missing/stale inputs stay unavailable. Marketlight provides public aggregate
liquidations, exchange-level funding/OI and optional account long/short ratios.
Blockmetric large movements are sampled provider-labelled observations, not a complete chain ledger.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result == result and result not in (float("inf"), float("-inf")) else None


def _utc(value: Any) -> datetime | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value) / (1000 if value > 10_000_000_000 else 1), timezone.utc)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _age_minutes(value: Any, now: datetime) -> float | None:
    stamp = _utc(value)
    return None if stamp is None else max(0.0, (now - stamp).total_seconds() / 60.0)


def _signal(status: str, direction: str, evidence: list[str], missing: list[str],
            coverage: int, required: int, notes: list[str] | None = None) -> dict[str, Any]:
    available = coverage >= required
    return {"status": status if available else "INSUFFICIENT DATA",
            "direction": direction if available else "unavailable",
            "evidence": evidence if available else [], "missing": missing,
            "coverage": coverage, "required_coverage": required, "notes": notes or []}


def _freshest(rows: Any, timestamp_key: str, now: datetime, max_age: float) -> tuple[dict | None, float | None]:
    if not isinstance(rows, list):
        return None, None
    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        age = _age_minutes(row.get(timestamp_key), now)
        if age is not None and age <= max_age:
            candidates.append((age, row))
    if not candidates:
        return None, None
    age, row = min(candidates, key=lambda item: item[0])
    return row, age


def build_shadow_signals(scan: dict[str, Any], now_utc: str | None = None) -> dict[str, Any]:
    """Build per-asset accumulation, squeeze and reversal shadow evidence."""
    now = _utc(now_utc) if now_utc else datetime.now(timezone.utc)
    if now is None:
        now = datetime.now(timezone.utc)
    fallback = scan.get("derivatives_fallback") or {}
    public = scan.get("public_market_data") or {}
    blockmetric = scan.get("blockmetric_data") or {}
    marketlight = scan.get("marketlight_data") or {}
    assets = {row.get("asset"): row for row in scan.get("assets", []) if isinstance(row, dict)}
    output = {"generated_at_utc": now.isoformat(), "mode": "shadow_only",
              "scores_influenced": False, "assets": {},
              "method_note": "Evidence coverage is not predictive confidence. Exploratory signals are excluded from all existing scores."}

    for asset in ("BTC", "ETH", "SOL"):
        tech = assets.get(asset, {})
        deriv = (fallback.get("assets") or {}).get(asset, {})
        pub = (public.get("assets") or {}).get(asset, {})
        bm = (blockmetric.get("assets") or {}).get(asset, {})
        ml = (marketlight.get("assets") or {}).get(asset, {})
        observations = pub.get("observations") or {}

        # Blockmetric large movements are sampled flow observations, not proof of whale accumulation.
        movement = bm.get("movement_summary_24h") or {}
        movement_items = movement.get("items") or []
        valid_movements = []
        for item in movement_items:
            if not isinstance(item, dict):
                continue
            age = _age_minutes(item.get("timestamp_utc"), now)
            amount = _number(item.get("usd"))
            if age is not None and age <= 180 and amount is not None and amount > 0:
                valid_movements.append((item, age, amount))
        inflow = _number(movement.get("labelled_exchange_inflow_usd"))
        outflow = _number(movement.get("labelled_exchange_outflow_usd"))
        if valid_movements and inflow is not None and outflow is not None:
            net_flow = inflow - outflow
            flow_direction = "net exchange inflow" if net_flow > 0 else "net exchange outflow" if net_flow < 0 else "balanced"
            accumulation = _signal("FLOW OBSERVATION ONLY", flow_direction,
                [f"Blockmetric sampled large movements: {len(valid_movements)} fresh labelled observations; exchange inflow \${inflow:,.0f}, outflow \${outflow:,.0f}, net \${net_flow:+,.0f} over the provider's 24h window."],
                [], 1, 1, ["Exchange flow is not proof of whale accumulation, buying or selling intent. The movement feed is sampled, provider-labelled and incomplete."])
        else:
            accumulation = _signal("UNAVAILABLE", "unavailable", [],
                ["Fresh Blockmetric large-movement observations and labelled exchange-flow totals"],
                0, 1, ["No CoinGlass data is used. Blockmetric requires an API key and confirmed public-display permission."])

        # Funding: prefer the selected public venue fallback, then freshest
        # Marketlight venue observation. Rate is normalized to decimal units.
        funding_row = deriv.get("funding") or {}
        funding = _number(funding_row.get("rate_pct"))
        funding = funding / 100 if funding is not None else None
        funding_age = _age_minutes(funding_row.get("observed_ms"), now)
        funding_venue = funding_row.get("venue")
        ml_funding, ml_funding_age = _freshest(
            (ml.get("funding") or {}).get("by_exchange"), "rate_ms", now, 30)
        if (funding is None or funding_age is None or funding_age > 30) and ml_funding:
            funding = _number(ml_funding.get("rate"))
            funding_age = ml_funding_age
            funding_venue = "Marketlight / " + str(ml_funding.get("exchange", "unknown"))

        # Marketlight account long/short ratio is a current snapshot, not a history.
        ls_bundle = ml.get("long_short") or {}
        ls_rows = ls_bundle.get("by_exchange") or []
        ls_row, ls_age = _freshest(ls_rows, "timestamp_ms", now, 360)
        ratio = _number(ls_row.get("ratio")) if ls_row else None
        squeeze_evidence, squeeze_missing = [], []
        direction = "mixed"
        if ratio is not None:
            if ratio >= 2.0:
                squeeze_evidence.append(f"{ls_row.get('exchange', 'Selected venue')} account long/short ratio is {ratio:.2f}:1; long crowding is elevated.")
                direction = "Long-liquidation risk elevated; short-squeeze risk comparatively lower"
            elif ratio <= 0.8:
                squeeze_evidence.append(f"{ls_row.get('exchange', 'Selected venue')} account long/short ratio is {ratio:.2f}:1; short crowding is elevated.")
                direction = "Short-squeeze risk elevated"
            else:
                squeeze_evidence.append(f"{ls_row.get('exchange', 'Selected venue')} account long/short ratio is {ratio:.2f}:1; no extreme crowding threshold met.")
        else:
            squeeze_missing.append("Fresh account long/short ratio (not published by every venue)")
        if funding is not None and funding_age is not None and funding_age <= 30:
            squeeze_evidence.append(f"Funding is {funding:.6f} per venue interval from {funding_venue or 'public venue'}.")
        else:
            squeeze_missing.append("Fresh funding snapshot")
        liq = ml.get("liquidations_4h") or {}
        liq_end = liq.get("to_ms") or (marketlight.get("liquidations_window") or {}).get("to_ms")
        liq_age = _age_minutes(liq_end, now)
        long_liq, short_liq = _number(liq.get("long_usd")), _number(liq.get("short_usd"))
        if long_liq is not None and short_liq is not None and liq_age is not None and liq_age <= 360:
            squeeze_evidence.append(f"Marketlight covered-exchange 4h liquidations: longs ${long_liq:,.0f}, shorts ${short_liq:,.0f}.")
        else:
            squeeze_missing.append("Fresh aggregated 4h liquidation window")
        squeeze = _signal("POSITIONING WATCH", direction, squeeze_evidence, squeeze_missing,
            len(squeeze_evidence), 2, ["Liquidations are realised events, not future liquidation levels.",
            "Account ratios count accounts, not position size; exchange coverage is partial."])

        # Divergence proxy: completed-candle spot aggressor flow + price/RSI.
        taker = _number((pub.get("features") or {}).get("spot_taker_imbalance_pct"))
        taker_age_seconds = _number((observations.get("spot_taker_imbalance_pct") or {}).get("age_seconds"))
        momentum, rsi = _number(tech.get("momentum_24h_pct")), _number(tech.get("rsi14"))
        rev_evidence, rev_missing = [], []
        if taker is not None and taker_age_seconds is not None and taker_age_seconds <= 21600:
            rev_evidence.append(f"Fresh spot taker imbalance proxy: {taker:+.2f}% of base volume.")
        else:
            rev_missing.append("Fresh spot taker imbalance")
        if momentum is not None:
            rev_evidence.append(f"Completed 4h-candle 24h price momentum: {momentum:+.2f}%.")
        else:
            rev_missing.append("24h price momentum")
        if rsi is not None:
            rev_evidence.append(f"4h RSI(14): {rsi:.1f}.")
        else:
            rev_missing.append("4h RSI(14)")
        rev_direction = "mixed"
        if taker is not None and momentum is not None and taker * momentum < 0:
            rev_direction = "bullish divergence watch" if taker > 0 else "bearish divergence watch"
        reversal = _signal("EARLY DIVERGENCE WATCH", rev_direction, rev_evidence, rev_missing,
            len(rev_evidence), 3, ["Spot taker imbalance is a Binance-local proxy, not whole-market CVD.",
            "Divergence is speculative and requires price-structure confirmation."])

        oi = deriv.get("open_interest") or {}
        ml_oi = ml.get("open_interest") or {}
        oi_age = _age_minutes(oi.get("observed_ms"), now)
        if oi.get("usd") is None or oi_age is None or oi_age > 60:
            oi = {"venue": "Marketlight aggregate", "usd": ml_oi.get("total_usd"),
                  "observed_ms": ml_oi.get("as_of_ms")}
            oi_age = _age_minutes(oi.get("observed_ms"), now)

        output["assets"][asset] = {
            "accumulation": accumulation, "squeeze": squeeze, "reversal": reversal,
            "data_quality": {
                "derivatives_funding_venue": funding_venue,
                "derivatives_open_interest_venue": oi.get("venue"),
                "derivatives_funding_age_minutes": round(funding_age, 1) if funding_age is not None else None,
                "derivatives_long_short_age_minutes": round(ls_age, 1) if ls_age is not None else None,
                "liquidations_age_minutes": round(liq_age, 1) if liq_age is not None else None,
                "spot_taker_age_minutes": round(taker_age_seconds / 60, 1) if taker_age_seconds is not None else None,
                "derivatives_fallback_available": bool(funding is not None or oi.get("usd") is not None),
                "spot_taker_available": taker is not None,
                "marketlight_available": bool(ml.get("available")),
                "blockmetric_configured": bool(bm.get("configured")),
            },
        }
    return output
