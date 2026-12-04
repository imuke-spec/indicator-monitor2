# Indicator Monitor 2

A separate public research dashboard for evaluating crypto opportunities across Revolut and Toros Finance. The original `indicator-monitor` repository is not modified.

## Current MVP

- Tracks BTC, ETH and SOL using public Binance 4-hour candles.
- Calculates EMA20/EMA50 trend, RSI(14), 4-hour momentum, relative volume and ATR.
- Produces a transparent 0–100 heuristic opportunity score and an indicative ATR-based stop reference.
- Refreshes every 15 minutes and on demand.
- Includes Revolut, Toros and DefiLlama due-diligence links.\n- Adds a dedicated Toros live monitor at `toros.html`: verified BTC1X, ETH1X and SOL1X Arbitrum vault references, public DEX market quotes/liquidity/volume where pairs are returned, and protocol-wide TVL context.

## Important limitations

- This is a research and paper-signal dashboard, not an automated trading bot.
- It does not connect to a Revolut account or claim to verify which assets are available to a particular UK account.
- It does not yet ingest Toros live product NAVs, vault liquidity, fees, leverage or contract data. Check the live Toros interface and documentation before acting.
- The scoring formula is a transparent starting hypothesis, not a proven profitable strategy. No profitability claim is made.
- No order execution, wallet connection, private keys or account credentials are used.

## Run locally

Open `index.html` in a modern browser. The dashboard requests public Binance market data; network access is required. GitHub Pages can host the static site.

## Next research milestones

1. Add validated Revolut UK asset-availability and spread checks (manual confirmation until an authorised API is available).
2. Add Toros product discovery with contract, chain, underlying, leverage, rebalance rules, TVL/liquidity, fees and audited source links.
3. Store historical candles and implement fee/slippage-aware walk-forward backtests.
4. Compare spot, 1x and leveraged strategies on risk-adjusted returns, drawdown and volatility.
5. Add paper-trade tracking and alerting before considering any execution integration.

## Methodology

The current score starts at 50 and adjusts for trend alignment, price vs EMA20, recent momentum, RSI regime and relative volume. Thresholds are provisional: >=68 bullish candidate, <=32 bearish candidate. A 2×ATR distance is shown as a volatility reference, not a guaranteed stop or risk limit. Re-evaluate parameters with out-of-sample tests before use.

## Data

- Binance public spot klines: `https://api.binance.com/api/v3/klines`
- Toros: https://toros.finance/
- Toros protocol metrics: https://defillama.com/protocol/toros

For research and education only. Crypto assets and DeFi products are high risk.