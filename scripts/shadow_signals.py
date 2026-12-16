"""Conservative, shadow-only signal summaries from provider observations.

These are evidence labels, not forecasts or trade instructions. Missing/stale
inputs stay unavailable. Derivatives positioning is one selected venue per asset.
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


def build_shadow_signals(scan: dict[str, Any], now_utc: str | None = None) -> dict[str, Any]:
    """Build per-asset accumulation, squeeze and reversal shadow evidence."""
    now = _utc(now_utc) if now_utc else datetime.now(timezone.utc)
    if now is None:
        now = datetime.now(timezone.utc)
    derivatives, public, glass = (scan.get("derivatives_data") or {},
                                scan.get("public_market_data") or {},
                                scan.get("coinglass_data") or {})
    assets = {row.get("asset"): row for row in scan.get("assets", []) if isinstance(row, dict)}
    output = {"generated_at_utc": now.isoformat(), "mode": "shadow_only",
              "scores_influenced": False, "assets": {},
              "method_note": "Evidence coverage is not predictive confidence. Exploratory signals are excluded from all existing scores."}
    for asset in ("BTC", "ETH", "SOL"):
        tech = assets.get(asset, {})
        deriv = (derivatives.get("assets") or {}).get(asset, {})
        pub = (public.get("assets") or {}).get(asset, {})
        cg = (glass.get("assets") or {}).get(asset, {})
        features, histories = deriv.get("features") or {}, deriv.get("histories") or {}
        updates, observations = deriv.get("source_updates") or {}, pub.get("observations") or {}

        # No whale inference from transfer counts or derivatives positioning.
        whale_obs = (cg.get("observations") or {}).get("exchange_balance_change_1d")
        if whale_obs and whale_obs.get("value") is not None and not whale_obs.get("stale"):
            accumulation = _signal("OBSERVATION ONLY", "unclassified",
                ["Provider-labelled exchange balance change is available; it is not proof of accumulation."],
                [], 1, 1, ["Large transfers are contextual only; transfer intent is not inferred."])
        else:
            accumulation = _signal("UNAVAILABLE", "unavailable", [],
                ["Timestamped exchange-flow / labelled whale evidence"], 0, 1)

        # Positioning is explicitly one selected perpetual venue per asset.
        ls_hist = histories.get("long_short_ratio_history_4h") or []
        latest_ls = next((row for row in reversed(ls_hist) if isinstance(row, dict) and _number(row.get("r")) is not None), None)
        ratio = _number(latest_ls.get("r")) if latest_ls else None
        funding = _number(features.get("funding_rate"))
        funding_age = _age_minutes(updates.get("funding_rate"), now)
        ls_age = _age_minutes(latest_ls.get("t"), now) if latest_ls else None
        squeeze_evidence, squeeze_missing = [], []
        direction = "mixed"
        if ratio is not None and ls_age is not None and ls_age <= 360:
            if ratio >= 2.0:
                squeeze_evidence.append(f"Selected venue long/short ratio is {ratio:.2f}:1, indicating crowded long positioning.")
                direction = "Long-liquidation risk elevated; short-squeeze risk comparatively lower"
            elif ratio <= 0.8:
                squeeze_evidence.append(f"Selected venue long/short ratio is {ratio:.2f}:1, indicating crowded short positioning.")
                direction = "Short-squeeze risk elevated"
            else:
                squeeze_evidence.append(f"Selected venue long/short ratio is {ratio:.2f}:1; no extreme crowding threshold met.")
        else:
            squeeze_missing.append("Fresh long/short ratio history")
        if funding is not None and funding_age is not None and funding_age <= 30:
            squeeze_evidence.append(f"Selected venue funding is {funding:.6f} in provider decimal units.")
        else:
            squeeze_missing.append("Fresh funding snapshot")
        liq_hist = histories.get("liquidation_history_4h") or []
        latest_liq = next((row for row in reversed(liq_hist) if isinstance(row, dict)
                           and _number(row.get("l")) is not None and _number(row.get("s")) is not None), None)
        liq_age = _age_minutes(latest_liq.get("t"), now) if latest_liq else None
        if latest_liq and liq_age is not None and liq_age <= 360:
            squeeze_evidence.append("Recent same-venue 4h liquidation observations exist; these are realised liquidations, not future liquidation levels.")
        else:
            squeeze_missing.append("Recent same-venue liquidation history")
        squeeze = _signal("POSITIONING WATCH", direction, squeeze_evidence, squeeze_missing,
            len(squeeze_evidence), 2, ["One selected perpetual market only; not a whole-market aggregate.",
            "Long/short ratios describe account positioning, not leverage or notional exposure."])

        # Divergence proxy only; requires fresh spot flow plus price and RSI context.
        taker = _number((pub.get("features") or {}).get("spot_taker_imbalance_pct"))
        taker_age = _number((observations.get("spot_taker_imbalance_pct") or {}).get("age_seconds"))
        momentum, rsi = _number(tech.get("momentum_24h_pct")), _number(tech.get("rsi14"))
        rev_evidence, rev_missing = [], []
        if taker is not None and taker_age is not None and taker_age <= 21600:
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

        output["assets"][asset] = {
            "accumulation": accumulation, "squeeze": squeeze, "reversal": reversal,
            "data_quality": {
                "derivatives_market": deriv.get("symbol"), "derivatives_exchange": deriv.get("exchange"),
                "derivatives_funding_age_minutes": round(funding_age, 1) if funding_age is not None else None,
                "derivatives_long_short_age_minutes": round(ls_age, 1) if ls_age is not None else None,
                "spot_taker_age_minutes": round(taker_age / 60, 1) if taker_age is not None else None,
                "derivatives_configured": bool(derivatives.get("configured")),
                "spot_taker_available": taker is not None,
                "coinglass_configured": bool(glass.get("configured")),
            },
        }
    return output
