# Indicator Monitor 2

A read-only crypto research dashboard for BTC, ETH and SOL, with a separate Toros product monitor. The original `indicator-monitor` repository is not modified.

## Current features

- Adds a Global Liquidity Monitor page with live public FRED macro series (Fed assets, US M2, Treasury General Account, reverse repo, real yields, broad dollar and high-yield spreads) plus DefiLlama global stablecoin supply. The weighted 0–100 score is coverage-adjusted, displays source dates and missing inputs, and is research context only. International central-bank M2/BIS data are linked but not yet included in the numeric composite.
- Builds a daily point-in-time liquidity history from public FRED, DefiLlama and Binance BTCUSDT candles. A scheduled GitHub Action refreshes `data/liquidity_history.json` daily; the page plots liquidity momentum against normalised BTC price and reports a one-day-lagged BTC spot/cash strategy versus buy-and-hold, drawdown, volatility, Sharpe and forward 30-day returns by score bucket.
- Historical strategy test is exploratory and in-sample: no fees, slippage, tax or cash yield; no leverage. FRED revised data may retain release-vintage look-ahead. It is not a standalone trade signal.

- Tracks BTC, ETH and SOL using public 4-hour candles from Kraken in the scheduled scan and public Binance market data in the live dashboard.
- Calculates EMA20/EMA50 trend, RSI(14), momentum, relative volume and ATR.
- Calculates the Bitcoin Pi Cycle Bottom using the 150-day EMA against 0.745 × the 471-day SMA, with a live ratio, threshold distance, traffic-light status and historical cross-below dates from the available daily candle window.
- Produces a transparent 0–100 heuristic opportunity score for underlying spot-market context.
- Runs the scheduled market scan every four hours and on workflow dispatch.\n- Adds completed-daily-candle accumulation signals for BTC and ETH: first-tranche watch, add-on-dip watch, recovery confirmed, or wait.\n- Includes a Toros monitor for six long products: BTC Bull 2X/3X, ETH Bull 2X/3X and SOL Bull 2X/3X.
- Checks public Arbitrum DEX pools for product-token market quotes, pool liquidity and 24-hour volume where indexed.
- Links each product to its Toros vault page and displays its contract address.
- Displays protocol-wide TVL from DefiLlama as context only.

## Toros data boundaries

The Toros page deliberately keeps separate:
- Underlying BTC/ETH/SOL spot prices.
- DEX market prices for the Toros product token.
- Individual vault NAV/redemption value.
- Current leverage/exposure and funding/management costs.

DEX prices and pool liquidity are not NAV, redemption capacity or guaranteed exit prices. Individual product NAV, live exposure and product-specific costs are not yet connected. The opportunity score for Toros products therefore remains disabled until those fields can be sourced and validated.

The SOL Bull 2X vault is linked directly at `https://toros.finance/vault/0xe9a71f5230a41aa09f4099a41d24450e85462fe1`. Contract and product identity should be rechecked against the official Toros page before any use.

## Important limitations

- Research and paper signals only; no trades are placed.
- No wallet connection, private keys, or account credentials.
- No direct Revolut account access or guarantee of UK product availability.
- The Pi Cycle Bottom is a slow, historically backtested heuristic, not a precise bottom timer or guarantee. Kraken's rolling OHLC endpoint limits the historical cross list to the daily data currently returned; it does not reconstruct the full 2015/2018/2022 history.
- The spot-market score and accumulation triggers are heuristics, not validated predictions or proven profitable strategies. Daily triggers use completed Kraken candles and do not account for your actual holdings or fills.
- Leveraged products can lose value rapidly. Automated rebalancing, funding, fees, slippage and tracking differences can materially change outcomes.

## Run locally

Open `index.html` or `toros.html` in a modern browser. Network access is required for public data feeds.

## Data sources

- Kraken public OHLC: `https://api.kraken.com/0/public/OHLC`
- Binance public market data: `https://api.binance.com/api/v3`
- DexScreener public token-pairs endpoint: `https://api.dexscreener.com/token-pairs/v1`
- DefiLlama Toros protocol data: `https://api.llama.fi/protocol/toros`
- Toros product pages and documentation: `https://toros.finance/` and `https://docs.toros.finance/products`

For research and education only. Crypto and leveraged DeFi products are high risk. Verify product terms, contract addresses, liquidity, fees and redemption conditions independently.
