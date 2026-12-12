"""Live smoke check for Marketlight's documented public endpoints.

This is an integration check, not a market-data completeness guarantee.
HTTP 403 is reported distinctly as provider access being blocked.
"""
from __future__ import annotations

import sys
from marketlight_data import ASSETS, fetch_marketlight_snapshots


def main() -> int:
    data = fetch_marketlight_snapshots()
    assets = data.get("assets", {})
    failures: list[str] = []
    access_blocked: list[str] = []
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
            error = str(
                reasons.get("derivatives")
                or reasons.get("open_interest")
                or reasons.get("funding")
                or ""
            )
            if "HTTP 403" in error:
                access_blocked.append(
                    f"{asset}: provider returned HTTP 403 (request access denied)"
                )
            else:
                failures.append(
                    f"{asset}: no usable OI or funding rows "
                    f"({error or 'empty response'})"
                )

    ls_error = data.get("unavailable", {}).get("long_short")
    total_ls = sum(
        len(((assets.get(asset, {}).get("long_short") or {}).get("by_exchange") or []))
        for asset in ASSETS
    )
    if ls_error:
        print(f"Long/short endpoint unavailable: {ls_error}")
        if "HTTP 403" in str(ls_error):
            access_blocked.append("Long/short endpoint: HTTP 403")
    else:
        print(f"Long/short account-ratio rows across assets: {total_ls}")

    liq_error = data.get("unavailable", {}).get("liquidations_4h")
    if liq_error:
        print(f"Liquidations endpoint unavailable: {liq_error}")
        if "HTTP 403" in str(liq_error):
            access_blocked.append("Liquidations endpoint: HTTP 403")

    if access_blocked:
        print(
            "BLOCKED: Marketlight denied API requests with HTTP 403; "
            "this is an access/network restriction, not a confirmed empty feed."
        )
        for item in access_blocked:
            print(f"ACCESS: {item}", file=sys.stderr)

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    if access_blocked:
        return 2

    print("PASS: live derivatives payloads are usable for BTC, ETH and SOL.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
