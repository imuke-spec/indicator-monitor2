# CoinGlass setup (optional)

The dashboard's CoinGlass panel is read-only. It does not need a trading API key or account permissions.

## 1. Create a CoinGlass API key

Create an API key in your CoinGlass account. The API uses the `CG-API-KEY` request header.

Plan coverage documented by CoinGlass:
- Liquidation exchange-list: available on all plans; this implementation requests the rolling 4-hour aggregate.
- Exchange balance list: available on all plans; CoinGlass documents hourly updates. Its supported-symbol list includes BTC and ETH but does not currently list SOL.
- Whale transfers: Startup, Standard, Professional or Enterprise; returns transfers of at least USD 10 million. Hobbyist does not include this endpoint.

Check current plan permissions and pricing with CoinGlass before subscribing. This project does not assume any subscription is active.

## 2. Add the key to GitHub Actions

In the repository, open **Settings → Secrets and variables → Actions → New repository secret**.

- Name: `COINGLASS_API_KEY`
- Secret: paste the API key from CoinGlass.

Do not paste the key into source files, dashboard JavaScript, issues, pull requests or chat. The scheduled workflow reads the secret as an environment variable and never writes it to the published JSON.

## 3. Verify

After the feature branch is reviewed and merged, the scheduled market scan will include `coinglass_data` in `data/scan.json`. Until the secret exists, the dashboard correctly displays the provider as not configured.

If the API key is present but a particular endpoint is not included in the account plan, that data remains unavailable. The dashboard does not replace missing whale or liquidation fields with zero.

## Interpretation limits

- Exchange balance changes cover the provider's labelled exchange set, not every exchange or every wallet.
- A decrease in exchange balances is not proof of accumulation; custodian movements and address reclassification can affect the series.
- Whale transfers are large transfers, not verified buys or sells. Only explicitly labelled exchange endpoints are classified as exchange inflow/outflow; all other transfers remain unclassified.
- Liquidation totals are rolling four-hour amounts, not liquidation price levels or a forecast of a squeeze.
- These data are context for research. They do not create an automatic trade signal.
