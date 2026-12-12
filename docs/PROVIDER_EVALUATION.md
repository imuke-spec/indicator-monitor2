# Provider evaluation and integration plan

## Objective
Improve read-only market intelligence for BTC, ETH and SOL without replacing the existing Kraken technical scan or Toros monitor. No trading, wallet signing or exchange account permissions.

## Provider comparison (checked 12 December 2026)

| Provider | Best use | BTC / ETH / SOL considerations | Access / constraints | Decision |
|---|---|---|---|---|
| Blockmetric | Unified derivatives, liquidations, positioning, large movements and exchange flows | Screener exposes open interest, OI changes, funding, long/short context and liquidations by coin; movement feed covers selected chains and Hyperliquid. Validate per-asset availability and exchange coverage. | Keyless trial: 25 requests/day/IP, 24h history, personal non-commercial use only. Free key: 1,000 requests/day and 30 days, personal use only. Business plan explicitly permits public display; verify terms and attribution. | Strongest unified feed candidate, but public dashboard use requires Business licence; three global calls per 4h scan. |
| Coinalyze | Cross-exchange futures OI, funding, liquidations and long/short history | Future-market catalogue must be queried to confirm exact BTC/ETH/SOL symbols and venue coverage. | API key required; docs state 40 calls/minute. Free API use is advertised; public display requires attribution. | Secondary independent derivatives source; implement after user supplies key. |
| CryptoQuant | Exchange flows, reserves, miner and entity/on-chain behaviour | BTC/ETH strongest; verify SOL endpoint support per metric rather than assuming all metrics cover all assets. | Basic free plan includes market data at daily resolution; on-chain exchange flows require Professional or above. Credit limits apply. | Candidate for accumulation intelligence if paid on-chain tier is justified. |
| Glassnode | Independent on-chain holder and network context | Strong BTC/ETH; verify SOL metric catalogue and API plan. | Plan and metric entitlements vary. | Alternative to CryptoQuant, not first implementation. |
| Velo | Institutional derivatives cross-check | Confirm asset and venue coverage. | Commercial product; likely higher cost. | Later/optional. |

## Implemented evaluation adapter
The Blockmetric adapter makes exactly three read-only requests per scan:
1. /screener: OI, OI changes, funding, positioning, 24h liquidations and liquidation-cluster context.
2. /liquidations/summary?hours=24: aggregate long/short liquidation totals and coverage metadata.
3. /movements: selected large transfers, exchange flows and Hyperliquid whale events; data is filtered to BTC/ETH/SOL locally.

The adapter stores provider metadata, unavailable states, and source timestamps. It does not publish raw wallet addresses. It does not feed any strategy score yet.

## Quota and licensing gate
The keyless Blockmetric trial is personal, non-commercial only; the free API key is also personal-use only. Neither is appropriate for publishing data in this public GitHub Pages dashboard. The Business plan is the documented tier that permits public display. The adapter therefore makes no requests unless BLOCKMETRIC_API_KEY is configured and BLOCKMETRIC_PUBLIC_DISPLAY_ALLOWED is explicitly true. Only set that repository variable after confirming a Business licence that covers this display, and store the key as a GitHub Actions secret. The adapter uses authenticated Bearer-token requests; no key is placed in the repository or scan.json.

## Validation gates before using data in scores
- All three assets have usable rows, with provider timestamps and no unreported missing venues.
- At least 7 days of scheduled observations for stability; ideally 30+ days for meaningful historical analysis.
- Cross-check funding/OI/liquidations against Coinalyze and one exchange source.
- Cross-check exchange flows/whale movements against an independent on-chain source.
- Record nulls as unavailable; never convert them to zero.
- Do not interpret exchange inflows as automatic selling or outflows as automatic accumulation.
- Do not enable strategy-score inputs until units, coverage, source semantics and staleness limits are tested.

## Coinalyze adapter
A read-only adapter is implemented in `scripts/coinalyze_data.py`. It queries the supported futures-market catalogue, selects one stable-margined perpetual per asset (Binance, then Bybit, then OKX), and requests current USD open interest, current funding, predicted funding, 24-hour 4h liquidation history and long/short ratio history. The API key is sent only in the `api_key` request header. Data is stored in `coinalyze_data` in `data/scan.json` and is not used by strategy scores. The scheduled workflow reads `COINALYZE_API_KEY` from repository Actions secrets. A CI smoke check reports only valid/missing/failed and never prints the key.

## Next phase
After the correctly named repository secret is available, verify live BTC/ETH/SOL market selection and provider response freshness. Compare overlapping observations over a shadow period before considering score inputs. Evaluate CryptoQuant only if its on-chain plan economics are justified. Keep CoinGlass isolated until its real provider error is diagnosed; do not remove it merely because a replacement is being evaluated.

Credential validation: the pull-request CI smoke check verifies that `COINALYZE_API_KEY` is injected without printing or exposing its value. A missing-secret result means the workflow did not receive the repository secret; a successful authenticated response confirms access.

CI rerun marker: revalidate provider credentials on the next pull-request workflow run; never log credential values.
