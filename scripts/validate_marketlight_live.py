"""Live smoke check for Marketlight's documented public endpoints.

This is an integration check, not a market-data completeness guarantee.
It reports per-asset coverage and fails if a derivatives endpoint for any
requested asset cannot provide at least one usable OI or funding observation.
"""
from __future__ import annotations

import sys
from marketlight_data import ASSETS, fetch_marketlight_snapshots


def main() -> int:
    data = fetch_marketlight_snapshots()
    assets = data.get("assets", {})
    failures: list[str] = []\n    access_blocked: list[str] = []
    print("Marketlight live API smoke check (read-only)")
    print(f"Requests completed: {data.get('request_count', 0)}")

    for asset in ASSETS:
        row = assets.get(asset, {})
        oi = row.get("open_interest") or {}
        funding = row.get("funding") or {}
        ls = row.get("long_short") or {}
        oi_rows = oi.get("by_exchange") or []
        funding_rows = funding.get("by_exchange") or []
        ls_rows = ls.get("by_exchange") or []
        liquidation = row.get("liquidations_4h")
        print(
            f"{asset}: OI exchanges={len(oi_rows)}, "
            f"funding exchanges={len(funding_rows)}, "
            f"account L/S exchanges={len(ls_rows)}, "
            f"4h liquidation={'available' if liquidation else 'unavailable'}"
        )
        if not oi_rows and not funding_rows:
            reasons = row.get("unavailable", {})
            failures.append(
                f"{asset}: derivatives feed has no usable OI or funding rows "
                f"({reasons.get('derivatives') or reasons.get('open_interest') or reasons.get('funding') or 'empty response'})"
            )

    ls_error = data.get("unavailable", {}).get("long_short")
    total_ls = sum(
        len(((assets.get(asset, {}).get("long_short") or {}).get("by_exchange") or []))
        for asset in ASSETS
    )
    if ls_error:
        print(f"Long/short endpoint unavailable: {ls_error}")
    else:
        print(f"Long/short account-ratio rows across assets: {total_ls}")

    liq_error = data.get("unavailable", {}).get("liquidations_4h")
    if liq_error:
        print(f"Liquidations endpoint unavailable: {liq_error}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    print("PASS: live derivatives payloads are usable for BTC, ETH and SOL.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
