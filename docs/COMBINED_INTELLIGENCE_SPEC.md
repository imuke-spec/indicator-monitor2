# Combined Intelligence Implementation Specification

## Objective
Build a read-only, aggressive opportunity research system for BTC, ETH and SOL. Give equal priority to (1) whale accumulation, (2) long/short squeeze setups and (3) early reversals. Aggressive describes opportunity detection, not permission to bypass risk controls.

## Existing system — preserve
- Static GitHub Pages dashboard in index.html and toros.html.
- Four-hour scheduled Kraken scan in scripts/market_scan.py.
- Live browser-side Binance 4-hour market snapshot.
- Completed-daily BTC/ETH accumulation rules and BTC Pi Cycle context.
- Toros page reads vault tokenPrice/getFundSummary and DEX liquidity separately. It does not yet read live position exposure, effective leverage or product-specific financing costs.
- Existing main branch must remain unchanged until the feature branch is reviewed and tested.

## Architecture
1. Data adapters: exchange OHLCV/trades/order books; derivatives funding/open interest/liquidations; on-chain exchange flows and labelled large transfers; macro/news catalysts. The first Binance public adapter is scripts/public_market_data.py: completed 4h Spot candles provide a last-24h taker-imbalance proxy, USD-M Futures premiumIndex supplies the current funding snapshot, and 4h openInterestHist supplies the notional change between its two latest observations. Each observation includes source, timestamp, age, units and stale status. Stale values are excluded from usable features. Optional scripts/coinglass_data.py adds CoinGlass 4h aggregate liquidations, provider-labelled exchange balance changes for BTC/ETH, and >=$10m whale transfers for BTC/ETH/SOL. It requires COINGLASS_API_KEY; whale transfers require a CoinGlass Startup-or-higher plan. CoinGlass exchange-balance data is documented as hourly and does not carry its own observation timestamp. SOL is not listed in the documented exchange-balance supported symbols, so that field remains unavailable. Whale transfers are displayed as evidence only and are not treated as proof of accumulation.
2. Data quality: UTC timestamps, closed-candle enforcement, schema/range validation, freshness, duplicate/gap detection, source provenance and explicit missing-data states.
3. Six analytical engines: technical, positioning/game theory, liquidity, whale/on-chain, catalysts/macro, and market regime.
4. Three strategy models: accumulation, squeeze and reversal. Each produces a 0–100 score, direction, evidence, counter-evidence, timestamp, expiry and invalidation conditions.
5. Decision fusion: equal-weight the three strategy scores. Do not silently redistribute weight when a strategy is missing; mark the overall score unavailable until all three are valid. Confidence is separate from opportunity.
6. Risk and product suitability: calculate entry/invalidation/targets and scenario risk; only assess a Toros product when its actual NAV, effective leverage, costs, liquidity and redemption mechanics are verified.
7. Presentation: dashboard, signal history, explanations and alerts. Research-only; no wallet connection or automated execution.

## Initial score design (provisional; must be backtested)
- Engine weights: technical 20%, game-theory/positioning 20%, liquidity 20%, whale intelligence 15%, catalysts 10%, market regime 15%.
- Strategy priority: accumulation 1/3, squeeze 1/3, reversal 1/3.
- Scores are not probabilities. Confidence must report data quality, independent confirmations, freshness and conflicting evidence separately.
- Missing or stale inputs are unknown, never zero, neutral, or bullish by default.
- No single source or indicator may independently create an actionable signal.

## Strategy definitions
### Accumulation
Evidence may include exchange netflows, labelled wallet flows, spot CVD/volume, price response to sell pressure, exchange reserves and derivatives/spot divergence. Transfers alone do not establish buying or selling intent.

### Squeeze
Evidence may include funding, open interest, liquidation concentrations, long/short positioning, order-book depth and price movement against crowded positioning. Negative funding or high OI alone is not a squeeze signal.

### Reversal
Evidence may include momentum divergence, failed breakdown/breakout, market-structure change, volume/CVD divergence and positioning extremes. Early signals are labelled speculative until price confirmation.

## Timeframes
- 4h: primary opportunity assessment.
- 1h: entry confirmation.
- Daily and weekly: market regime and structural context.
- 15m: optional execution timing only; never overrides higher-timeframe invalidation.

## Data and operational rules
- Use completed candles only for calculations.
- Normalise timestamps to UTC and retain source, symbol, interval and retrieval time.
- Validate OHLC consistency, positive prices, non-negative volume, monotonic timestamps and duplicate timestamps.
- Detect stale feeds and missing intervals; do not interpolate market prices for signal generation. Binance and CoinGlass adapter failures are isolated per endpoint and per asset; unavailable or stale features remain excluded rather than being coerced to zero. CoinGlass credentials are read only from the COINGLASS_API_KEY environment variable supplied to the scheduled workflow as a repository Actions secret; no key is stored in the repository or browser.
- Keep secrets out of browser code, repository files and published JSON.
- Record calculation version and input provenance with each signal.
- Never label a DEX quote as NAV, redemption value or executable liquidity.
- Never infer Toros effective leverage from a product's target multiple.
- Keep existing pages and scheduled workflows operational during development.

## Validation gates
1. Unit tests for candle validation, completed-candle filtering, score bounds, missing-data handling and equal strategy weights.
2. Integration tests using deterministic fixtures, not live API responses.
3. Historical backtests with fees, slippage and applicable funding/financing; avoid look-ahead bias.
4. Out-of-sample and walk-forward validation; compare against simple baselines.
5. Deploy only after branch checks pass and a human review confirms the existing dashboard and Toros page remain intact.

## Phased delivery
1. Data reliability and test foundation.
2. Three strategy scanners.
3. Six-engine fusion and confidence.
4. Verified Toros product economics.
5. Backtesting and robustness.
6. Dashboard, signal history and monitoring.

## Explicit non-goals
- No automated trading or wallet signing.
- No guarantee of profitability.
- No assumed API access, subscription entitlement or product availability.
- No fabricated whale labels, institutional intent, liquidation maps or leverage values.
