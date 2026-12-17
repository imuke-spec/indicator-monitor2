"""Read-only multi-exchange order-book intelligence.

Public REST snapshots only. Resting liquidity is not executed flow and can be
cancelled; this module is shadow research and never changes trade signals.
"""
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ASSETS = {
    "BTC": {"okx": "BTC-USDT", "coinbase": "BTC-USD", "kraken": "XBTUSD", "gateio": "BTC_USDT"},
    "ETH": {"okx": "ETH-USDT", "coinbase": "ETH-USD", "kraken": "ETHUSD", "gateio": "ETH_USDT"},
    "SOL": {"okx": "SOL-USDT", "coinbase": "SOL-USD", "kraken": "SOLUSD", "gateio": "SOL_USDT"},
}


def _get_json(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": "indicator-monitor2/1.0",
                                                "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _levels(rows):
    out = []
    for row in rows or []:
        try:
            price, size = float(row[0]), float(row[1])
            if math.isfinite(price) and math.isfinite(size) and price > 0 and size > 0:
                out.append((price, size))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def normalize_book(provider, payload):
    """Return normalized bids/asks from Binance, OKX, Bybit or Coinbase."""
    if provider == "binance":
        return _levels(payload.get("bids")), _levels(payload.get("asks"))
    if provider == "okx":
        data = (payload.get("data") or [{}])[0]
        return _levels(data.get("bids")), _levels(data.get("asks"))
    if provider == "bybit":
        data = payload.get("result") or {}
        return _levels(data.get("b")), _levels(data.get("a"))
    if provider == "coinbase" or provider == "gateio":
        return _levels(payload.get("bids")), _levels(payload.get("asks"))
    if provider == "kraken":
        result = payload.get("result") or {}
        book = next((value for key, value in result.items() if key != "last" and isinstance(value, dict)), {})
        return _levels(book.get("bids")), _levels(book.get("asks"))
    raise ValueError("Unsupported order-book provider: " + str(provider))


def summarize_book(bids, asks):
    bids, asks = _levels(bids), _levels(asks)
    if not bids or not asks:
        raise ValueError("Order book requires non-empty bid and ask sides")
    best_bid = max(p for p, _ in bids)
    best_ask = min(p for p, _ in asks)
    if best_ask <= best_bid:
        raise ValueError("Crossed or invalid order book")
    mid = (best_bid + best_ask) / 2
    spread_bps = (best_ask - best_bid) / mid * 10000
    band = mid * 0.01
    bid_depth = sum(p * q for p, q in bids if p >= mid - band)
    ask_depth = sum(p * q for p, q in asks if p <= mid + band)
    total = bid_depth + ask_depth
    imbalance = (bid_depth - ask_depth) / total if total else None
    def wall(levels, side):
        eligible = [(p, q, p*q) for p, q in levels if abs(p-mid)/mid <= 0.02]
        if not eligible:
            return None
        p, q, value = max(eligible, key=lambda x: x[2])
        return {"price": round(p, 8), "size": round(q, 8),
                "notional_usd": round(value, 2),
                "distance_from_mid_pct": round((p/mid-1)*100, 4),
                "side": side}
    return {"mid_price": round(mid, 8), "spread_bps": round(spread_bps, 3),
            "bid_depth_1pct_usd": round(bid_depth, 2),
            "ask_depth_1pct_usd": round(ask_depth, 2),
            "depth_imbalance": round(imbalance, 4) if imbalance is not None else None,
            "largest_bid_wall_2pct": wall(bids, "bid"),
            "largest_ask_wall_2pct": wall(asks, "ask"),
            "interpretation": "Snapshot of resting orders only; walls can be cancelled and are not executed trades."}


def _requests_for(asset):
    markets = ASSETS[asset]
    return [
        ("kraken_spot", "kraken", f"https://api.kraken.com/0/public/Depth?pair={markets['kraken']}&count=500"),
        ("okx_spot", "okx", f"https://www.okx.com/api/v5/market/books?instId={markets['okx']}&sz=400"),
        ("okx_swap", "okx", f"https://www.okx.com/api/v5/market/books?instId={markets['okx']}-SWAP&sz=400"),
        ("gateio_spot", "gateio", f"https://api.gateio.ws/api/v4/spot/order_book?currency_pair={markets['gateio']}&limit=500"),
        ("coinbase_spot", "coinbase", f"https://api.exchange.coinbase.com/products/{markets['coinbase']}/book?level=2"),
    ]


def fetch_asset_orderbook(asset, transport=_get_json, now=None):
    if asset not in ASSETS:
        raise ValueError("Unsupported asset: " + str(asset))
    now = now or datetime.now(timezone.utc)
    observations, unavailable = {}, {}
    for name, provider, url in _requests_for(asset):
        try:
            payload = transport(url, timeout=12)
            bids, asks = normalize_book(provider, payload)
            summary = summarize_book(bids, asks)
            observations[name] = {"provider": provider, "market_type": name.split("_")[-1],
                                  "observed_at": now.isoformat(), **summary}
        except Exception as exc:
            unavailable[name] = str(exc)[:240]
    valid = list(observations.values())
    imbalances = [x["depth_imbalance"] for x in valid if x.get("depth_imbalance") is not None]
    consensus = (sum(imbalances)/len(imbalances)) if imbalances else None
    if len(valid) >= 2 and consensus is not None:
        bias = "BID_HEAVY" if consensus >= 0.10 else ("ASK_HEAVY" if consensus <= -0.10 else "BALANCED")
    else:
        bias = "INSUFFICIENT_CROSS_VENUE_DATA"
    return {"asset": asset, "generated_at": now.isoformat(),
            "coverage": f"{len(valid)}/{len(_requests_for(asset))} order-book endpoints",
            "cross_venue_depth_imbalance": round(consensus, 4) if consensus is not None else None,
            "cross_venue_bias": bias, "observations": observations,
            "unavailable": unavailable,
            "limitations": ["REST snapshots from Kraken, OKX, Gate.io and Coinbase, not a continuous order-book history",
                            "No executed-trade CVD or absorption calculation",
                            "Resting walls can be cancelled or spoofed",
                            "Shadow-only: does not affect market score or BTC rotation"]}


def fetch_orderbook_intelligence(now=None, transport=_get_json):
    generated = now or datetime.now(timezone.utc)
    assets = {}
    for asset in ASSETS:
        try:
            assets[asset] = fetch_asset_orderbook(asset, transport, generated)
        except Exception as exc:
            assets[asset] = {"asset": asset, "coverage": "0/5 order-book endpoints",
                             "observations": {}, "unavailable": {"asset": str(exc)[:240]}}
    return {"generated_at": generated.isoformat(), "source": "Public exchange REST order-book snapshots",
            "mode": "shadow_only", "assets": assets}
