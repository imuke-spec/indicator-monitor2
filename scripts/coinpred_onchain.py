"""Keyless Coinpred on-chain fallback for shadow-only whale research."""
from __future__ import annotations
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://coinpred.com/api/v1/onchain"

SOLANA_RPC = "https://solana-rpc.publicnode.com"
# Community-labelled exchange hot wallets: a small sample, not total reserves.
SOLANA_EXCHANGE_WALLETS = {
    "Coinbase": "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM",
    "Binance": "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9",
}

def _solana_exchange_snapshot(previous_scan: dict | None = None, sol_price_usd: float | None = None) -> dict:
    addresses = list(SOLANA_EXCHANGE_WALLETS.values())
    body = {"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
            "params": [addresses, {"encoding": "base64", "commitment": "confirmed"}]}
    req = urllib.request.Request(SOLANA_RPC, data=json.dumps(body).encode(),
        headers={"User-Agent": "indicator-monitor2/1.0", "Content-Type": "application/json",
                 "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("error"):
        raise RuntimeError(str(payload["error"]))
    values = (payload.get("result") or {}).get("value")
    if not isinstance(values, list) or len(values) != len(addresses):
        raise RuntimeError("Solana RPC returned an incomplete account snapshot")
    accounts = []
    for (label, address), account in zip(SOLANA_EXCHANGE_WALLETS.items(), values):
        if not isinstance(account, dict) or not isinstance(account.get("lamports"), int):
            raise RuntimeError(f"Solana RPC did not return a balance for labelled {label} wallet")
        accounts.append({"label": label, "address": address,
                         "balance_sol": account["lamports"] / 1_000_000_000})
    total = sum(x["balance_sol"] for x in accounts)
    old = (((previous_scan or {}).get("coinpred_onchain") or {}).get("assets") or {}).get("SOL") or {}
    previous = old.get("exchange_balances") or {}
    old_total = previous.get("total_sol")
    delta = total - float(old_total) if isinstance(old_total, (int, float)) else None
    result = {"provider": "Solana public RPC (PublicNode)",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "accounts": accounts, "total_sol": total,
        "delta_sol_since_previous_scan": delta,
        "delta_usd_since_previous_scan": delta * sol_price_usd if delta is not None and isinstance(sol_price_usd, (int, float)) else None,
        "previous_observed_at_utc": previous.get("observed_at_utc"),
        "wallet_count": len(accounts),
        "coverage_note": "Two community-labelled exchange wallets only; not total Solana exchange reserves or network-wide flows."}
    return result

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

def fetch_coinpred_onchain(previous_scan: dict | None = None, sol_price_usd: float | None = None) -> dict:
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
    try:
        result["assets"]["SOL"]["exchange_balances"] = _solana_exchange_snapshot(previous_scan, sol_price_usd)
        result["assets"]["SOL"]["coverage"] = 1
        result["available"] = True
    except Exception as exc:
        result["errors"].append("SOL exchange balance snapshot: " + str(exc))
    return result
