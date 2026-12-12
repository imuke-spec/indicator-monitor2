"""Transparent, read-only strategy scanners for Indicator Monitor 2.

These functions score supplied, timestamped features. They do not fetch data,
place orders, or infer missing observations. Feature values must be calculated
by trusted adapters and carry source provenance at the integration layer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class StrategyResult:
    strategy: str
    score: float | None
    bias: str
    coverage: int
    required_coverage: int
    evidence: tuple[str, ...]
    missing: tuple[str, ...]
    notes: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "score": self.score,
            "bias": self.bias,
            "coverage": self.coverage,
            "required_coverage": self.required_coverage,
            "evidence": list(self.evidence),
            "missing": list(self.missing),
            "notes": list(self.notes),
        }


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


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _feature_points(value: Any, transform) -> float | None:
    number = _finite(value)
    return None if number is None else _clamp(transform(number))


def _result(name: str, components: Mapping[str, float | None],
            required: int, notes: tuple[str, ...] = ()) -> StrategyResult:
    observed = [(key, value) for key, value in components.items() if value is not None]
    missing = tuple(key for key, value in components.items() if value is None)
    if len(observed) < required:
        return StrategyResult(name, None, "unavailable", len(observed), required,
                              (), missing, notes + ("Insufficient independent feature coverage; no score published.",))
    # Positive values support bullish opportunity; negative values support bearish.
    signed_mean = sum(value for _, value in observed) / len(observed)
    intensity = sum(abs(value) for _, value in observed) / len(observed)
    # Score expresses strength of the opportunity, while bias carries direction.
    score = round(intensity * 100.0, 2)
    if abs(signed_mean) < 0.15:
        bias = "mixed"
    else:
        bias = "bullish" if signed_mean > 0 else "bearish"
    evidence = tuple(key for key, value in observed if abs(value) >= 0.2)
    return StrategyResult(name, score, bias, len(observed), required,
                          evidence, missing, notes)


def accumulation_score(features: Mapping[str, Any]) -> StrategyResult:
    """Score evidence consistent with accumulation/distribution.

    Expected features:
      exchange_netflow_z: negative means net exchange outflow (bullish proxy)
      whale_net_accumulation_z: positive means large-holder accumulation
      spot_cvd_change_pct: positive means aggressive spot buying
      spot_relative_volume: >1 means above-baseline spot volume
      higher_lows: boolean/0-1 structure confirmation
    """
    netflow = _feature_points(features.get("exchange_netflow_z"),
                              lambda x: -x / 2.0)
    whale = _feature_points(features.get("whale_net_accumulation_z"),
                            lambda x: x / 2.0)
    cvd = _feature_points(features.get("spot_cvd_change_pct"),
                          lambda x: x / 2.0)
    volume = _feature_points(features.get("spot_relative_volume"),
                             lambda x: (x - 1.0) / 0.75)
    structure_raw = _finite(features.get("higher_lows"))
    structure = None if structure_raw is None else _clamp(2 * structure_raw - 1)
    return _result("accumulation", {
        "exchange_netflow_z": netflow,
        "whale_net_accumulation_z": whale,
        "spot_cvd_change_pct": cvd,
        "spot_relative_volume": volume,
        "higher_lows": structure,
    }, 3, ("Exchange outflow is a proxy, not proof of cold-storage accumulation.",
           "Whale labels and entity clustering depend on provider methodology."))


def squeeze_score(features: Mapping[str, Any]) -> StrategyResult:
    """Score squeeze potential from crowding, OI, liquidations and price confirmation.

    Expected features:
      funding_rate_pct: positive crowded longs; negative crowded shorts
      open_interest_change_pct: rising OI increases leverage/crowding context
      long_liquidation_usd, short_liquidation_usd: same-window liquidation values
      price_breakout_atr: signed distance beyond a defined range in ATR units
      spot_relative_volume: volume confirmation
    """
    funding = _feature_points(features.get("funding_rate_pct"),
                              lambda x: -x / 0.03)
    oi = _feature_points(features.get("open_interest_change_pct"),
                         lambda x: x / 10.0)
    long_liq = _finite(features.get("long_liquidation_usd"))
    short_liq = _finite(features.get("short_liquidation_usd"))
    liquidation = None
    if long_liq is not None and short_liq is not None and min(long_liq, short_liq) >= 0:
        total = long_liq + short_liq
        liquidation = 0.0 if total == 0 else _clamp((short_liq - long_liq) / total)
    breakout = _feature_points(features.get("price_breakout_atr"),
                               lambda x: x / 1.5)
    volume = _feature_points(features.get("spot_relative_volume"),
                             lambda x: (x - 1.0) / 0.75)
    return _result("squeeze", {
        "funding_rate_pct": funding,
        "open_interest_change_pct": oi,
        "liquidation_imbalance": liquidation,
        "price_breakout_atr": breakout,
        "spot_relative_volume": volume,
    }, 3, ("Funding is interpreted contrarily: positive funding leans bearish; negative leans bullish.",
           "Liquidation imbalance is directional context, not a standalone squeeze trigger.",
           "OI expansion alone is not directional; combine with price and liquidation evidence."))


def reversal_score(features: Mapping[str, Any]) -> StrategyResult:
    """Score early reversal evidence across momentum and market structure.

    Expected features:
      rsi_change: RSI-point change over a fixed, documented lookback
      macd_histogram_change_pct: signed change scaled by adapter to percent
      price_change_pct: signed return over matching lookback
      reclaim_ema20: boolean/0-1 close reclaim
      volume_impulse: relative volume minus 1
      divergence: +1 bullish divergence, -1 bearish divergence, 0 none
    """
    rsi = _feature_points(features.get("rsi_change"), lambda x: x / 10.0)
    macd = _feature_points(features.get("macd_histogram_change_pct"),
                           lambda x: x / 2.0)
    price = _feature_points(features.get("price_change_pct"),
                            lambda x: x / 2.0)
    reclaim_raw = _finite(features.get("reclaim_ema20"))
    reclaim = None if reclaim_raw is None else _clamp(2 * reclaim_raw - 1)
    volume = _feature_points(features.get("volume_impulse"),
                             lambda x: x / 0.75)
    divergence_raw = _finite(features.get("divergence"))
    divergence = None if divergence_raw is None else _clamp(divergence_raw)
    return _result("reversal", {
        "rsi_change": rsi,
        "macd_histogram_change_pct": macd,
        "price_change_pct": price,
        "reclaim_ema20": reclaim,
        "volume_impulse": volume,
        "divergence": divergence,
    }, 3, ("Feature lookbacks and units must be consistent across assets and runs.",
           "A reversal score does not establish that a new trend has been confirmed."))


def combine_strategies(results: Mapping[str, StrategyResult]) -> dict[str, Any]:
    """Equal-weight all three opportunity scores; never redistribute missing weight."""
    names = ("accumulation", "squeeze", "reversal")
    selected = [results.get(name) for name in names]
    if any(item is None or item.score is None for item in selected):
        return {
            "opportunity_score": None,
            "bias": "unavailable",
            "strategy_scores": {
                name: None if results.get(name) is None else results[name].score
                for name in names
            },
            "note": "All three strategy scores are required; missing scores are not reweighted.",
        }
    scores = [item.score for item in selected if item is not None]
    biases = [item.bias for item in selected if item is not None]
    if all(bias == "bullish" for bias in biases):
        bias = "bullish"
    elif all(bias == "bearish" for bias in biases):
        bias = "bearish"
    elif all(bias == "mixed" for bias in biases):
        bias = "mixed"
    else:
        bias = "conflicting"
    return {
        "opportunity_score": round(sum(scores) / 3.0, 2),
        "bias": bias,
        "strategy_scores": dict(zip(names, scores)),
        "note": "Equal one-third strategy weighting. Score is opportunity intensity, not probability.",
    }
