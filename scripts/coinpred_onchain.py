"""Keyless Coinpred on-chain fallback for shadow-only whale research."""
from __future__ import annotations
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://coinpred.com/api/v1/onchain"

def _get(path: str, params: dict | None = None) -> dict:
    query = urllib.parse.urlencode(params or {})
    url = BASE + path + ("?" + query if query else "")
    req = urllib.request.Request(url, headers={
        "User-Agent": "indicator-monitor2/1.0",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise RuntimeError("Coinpred returned an invalid or unsuccessful response")
    return payload

def fetch_coinpred_onchain() -> dict:
    """Fetch one event feed and BTC/ETH hourly exchange flows; no key required."""
    result = {
        "provider": "Coinpred public on-chain API",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "available": False,
        "assets": {},
        "errors": [],
        "source_urls": {
            "feed": "https://coinpred.com/api/v1/onchain/feed",
            "flows": "https://coinpred.com/api/v1/onchain/flows",
        },
    }
    for asset in ("BTC", "ETH", "SOL"):
        result["assets"][asset] = {"events": [], "flow": None, "coverage": 0}
    try:
        feed = _get("/feed", {"limit": 200, "lang": "en"})
        events = (feed.get("data") or {}).get("events") or []
        result["feed_generated_at"] = (feed.get("meta") or {}).get("generatedAt")
        for event in events:
            if not isinstance(event, dict):
                continue
            chain = str(event.get("chain", "")).lower()
            asset = "BTC" if chain == "btc" else "ETH" if chain == "eth" else None
            if asset:
                result["assets"][asset]["events"].append(event)
        result["available"] = True
    except Exception as exc:
        result["errors"].append("feed: " + str(exc))
    for asset, family in (("BTC", "BTC"), ("ETH", "ETH")):
        try:
            payload = _get("/flows", {"family": family, "bucket": 3600, "days": 1})
            data = payload.get("data") or {}
            series = data.get("series") or []
            result["assets"][asset]["flow"] = {
                "series": series,
                "family": data.get("family", family),
                "exchange": data.get("exchange"),
                "generated_at": (payload.get("meta") or {}).get("generatedAt"),
                "source": (payload.get("meta") or {}).get("source", "Coinpred labeled exchange wallets"),
            }
            result["assets"][asset]["coverage"] += 1
            result["available"] = True
        except Exception as exc:
            result["errors"].append(f"{asset} flows: {exc}")
    return result
