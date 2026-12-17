# Indicator Monitor 2

A read-only crypto research dashboard for BTC, ETH and SOL, with a separate Toros product monitor. The original `indicator-monitor` repository is not modified.

## Current features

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

## Bitcoin on-chain valuation module

- The main dashboard embeds the publisher-hosted Checkonchain Onchain Originals chart: Price, Cointime Price, Balanced Price, Delta Price, True Mean Price, Realised Price, Vaulted Price and MVRV standard-deviation bands.
- The chart remains hosted by Checkonchain; this is not a locally calculated or independently refreshed data feed. The repository snapshot inspected for the integration contained observations through 2026-02-19, so users must check the chart's latest plotted date before relying on it.
- On-chain valuation is display-only and does not affect opportunity scores, accumulation triggers or BTC Rotation Engine decisions. No valuation status is generated until a current, licensed/reusable underlying data feed is validated.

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
- Keyless derivatives fallback for perpetual funding and open interest: OKX, Hyperliquid and Bybit public APIs. Each value is labelled with its venue and is never combined into a whole-market estimate.
- Public perpetual funding/open-interest fallback: OKX, Hyperliquid and Bybit public APIs (no API key required). Each metric retains its venue; values are not combined into a whole-market estimate.
- DexScreener public token-pairs endpoint: `https://api.dexscreener.com/token-pairs/v1`
- DefiLlama Toros protocol data: `https://api.llama.fi/protocol/toros`
- Toros product pages and documentation: `https://toros.finance/` and `https://docs.toros.finance/products`

Derivatives funding and open-interest fallback data are venue-specific and may be delayed or unavailable. Long/short positioning and liquidation history are not supplied by this fallback, so related shadow signals remain unavailable rather than inferred.

The public derivatives fallback does not provide long/short-ratio or liquidation-history data; related shadow signals remain unavailable rather than inferred. Public endpoints can be rate-limited or unavailable.

For research and education only. Crypto and leveraged DeFi products are high risk. Verify product terms, contract addresses, liquidity, fees and redemption conditions independently.

## EMA + MACD + SMA200 research strategy

The rotation backtest now also tests a stricter daily trend-confluence rule: two consecutive completed daily closes above the 200-day SMA, with EMA20 above EMA50, MACD(12,26) above its 9-day signal, and MACD above zero. It holds 1x spot BTC when the conditions are not met and uses a theoretical 2x daily-return proxy only while confirmed bullish. A signal at a completed close applies to the following day's return. The comparison starts after a 200-day warm-up and uses the same dates for buy-and-hold and rotation. A 0.20% cost is assumed for each change in exposure. This is a research candidate, not a proven profitable strategy or a Toros product backtest; it requires out-of-sample and product-specific validation before GREEN can be enabled.

## BTC Rotation Engine

The separate `rotation.html` page is a cautious, read-only BTC spot-to-2x research aid. It reads the latest scheduled `data/scan.json` and checks completed-daily trend, 4-hour trend, 24-hour momentum, Binance spot taker imbalance and scan freshness. It does not place trades or access wallets.

A live entry candidate requires a fresh scan, completed daily close above daily EMA20, 4-hour price above EMA20 with EMA20 above EMA50, positive 24-hour momentum, and fresh positive Binance spot taker imbalance. The candidate must persist across two consecutive scheduled scans 3–6 hours apart. A stale scan, missing value or stale flow observation fails closed. Two bearish scans are required for a confirmed risk-off warning; this is not an automatic sell instruction.

GREEN is a technical entry signal only: it appears after two consecutive fresh scans pass the live daily trend, 4-hour trend, positive momentum and fresh positive spot-flow gates. It is not a validated strategy or an automatic trade instruction. The historical comparison currently tests only a daily trend-core proxy because historical spot-flow observations are not retained. It compares buy-and-hold BTC with a theoretical daily-reset 2x exposure while in trend, using a 0.10% assumed switch cost. This is exploratory only and excludes funding, actual product fees, slippage, spreads, tracking error, liquidation, NAV and redemption limits.

The selected reference product is Toros BTCBULL2X on Arbitrum (vault `0xe3254397f5d9c0b69917ebb49b49e103367b406f`). Official documentation lists a 0.2% buy fee and 0.2% sell fee (0.4% round trip), with no management, streaming or performance fee for leveraged tokens. The product uses money-market borrowing against BTC collateral and automated drift-based rebalancing; borrowing interest accrues continuously, while rebalancing can incur gas and slippage. The dashboard now records these verified static terms. Live NAV, effective leverage, live/historical borrow rates, historical NAV, redemption capacity and tracking error are not connected, so there is still no product-specific backtest; a GREEN technical signal does not validate Toros product performance. The theoretical 2x proxy must not be mistaken for Toros product performance.