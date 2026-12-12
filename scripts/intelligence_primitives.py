"""Validated data and score-fusion primitives for Indicator Monitor 2.

This module deliberately contains no network clients and makes no market prediction.
Adapters must supply timestamped observations with provenance.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence


@dataclass(frozen=True)
class CandleValidation:
    valid: tuple[dict[str, float | int], ...]
    rejected: int
    duplicate_timestamps: int
    out_of_order: int


def _finite_number(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def validate_candles(
    candles: Iterable[Mapping[str, Any]],
) -> CandleValidation:
    """Validate OHLCV rows; preserve input order and reject invalid rows.

    Required fields: open_time (Unix milliseconds), open, high, low, close,
    volume. Timestamps must be strictly increasing among accepted rows.
    """
    accepted: list[dict[str, float | int]] = []
    seen: set[int] = set()
    rejected = duplicates = out_of_order = 0
    last_timestamp: int | None = None

    for row in candles:
        try:
            timestamp = int(row["open_time"])
            values = {
                key: float(row[key])
                for key in ("open", "high", "low", "close", "volume")
            }
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected += 1
            continue

        if timestamp in seen:
            duplicates += 1
            rejected += 1
            continue
        if last_timestamp is not None and timestamp < last_timestamp:
            out_of_order += 1
            rejected += 1
            continue
        if timestamp < 0 or not all(math.isfinite(v) for v in values.values()):
            rejected += 1
            continue

        o, h, low, close, volume = (
            values["open"], values["high"], values["low"],
            values["close"], values["volume"]
        )
        if min(o, h, low, close) <= 0 or volume < 0:
            rejected += 1
            continue
        if h < max(o, low, close) or low > min(o, h, close):
            rejected += 1
            continue

        accepted.append({"open_time": timestamp, **values})
        seen.add(timestamp)
        last_timestamp = timestamp

    return CandleValidation(tuple(accepted), rejected, duplicates, out_of_order)


def completed_candles(
    candles: Sequence[Mapping[str, Any]],
    interval_ms: int,
    now_ms: int,
) -> list[Mapping[str, Any]]:
    """Return only candles whose close boundary is at or before now_ms."""
    if interval_ms <= 0:
        raise ValueError("interval_ms must be positive")
    result = []
    for candle in candles:
        try:
            opened = int(candle["open_time"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if opened >= 0 and opened + interval_ms <= now_ms:
            result.append(candle)
    return result


def _score(value: Any) -> float | None:
    if not _finite_number(value):
        return None
    number = float(value)
    return number if 0.0 <= number <= 100.0 else None


def equal_priority_opportunity(
    strategy_scores: Mapping[str, Any],
) -> float | None:
    """Average the three equally weighted strategies; missing means unavailable."""
    required = ("accumulation", "squeeze", "reversal")
    scores = [_score(strategy_scores.get(name)) for name in required]
    if any(value is None for value in scores):
        return None
    return round(sum(value for value in scores if value is not None) / 3.0, 2)


def confidence_score(
    data_quality: Any,
    independent_confirmations: int,
    freshness: Any,
) -> float | None:
    """Provisional confidence index; not a probability of success.

    Inputs are bounded 0-100. Confirmation count saturates at 3 independent
    source families. Missing inputs make confidence unavailable.
    """
    quality = _score(data_quality)
    fresh = _score(freshness)
    if quality is None or fresh is None:
        return None
    if isinstance(independent_confirmations, bool) or not isinstance(
        independent_confirmations, int
    ) or independent_confirmations < 0:
        return None
    confirmation_component = min(independent_confirmations, 3) / 3.0 * 100.0
    value = quality * 0.5 + confirmation_component * 0.3 + fresh * 0.2
    return round(value, 2)
