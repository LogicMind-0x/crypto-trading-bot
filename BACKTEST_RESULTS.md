# Backtest results: 19 Dec 2025 to 19 Dec 2026 (1 year, Bitget spot)

Starting capital 1,150 USDT (about INR 1,00,000). Includes 0.1% fees and 0.05% slippage per fill.
Coins: BTC, ETH, SOL. Long only, no leverage.

| | Bot (final settings: 4h candles, daily trend filter) | Buy and hold (equal BTC/ETH/SOL) |
|---|---|---|
| Return | **-5.6%** (1,150 -> 1,086 USDT) | **-48.3%** |
| Worst drawdown | 7.4% | 60.5% |
| Trades | 31 | 0 |
| Win rate | 22.6% | n/a |

First version (1h candles) lost 14.2% with 140 trades and hit the 15% drawdown halt.

## What this means
- This was a falling market: BTC, ETH and SOL lost about half their value over the year.
- The bot mostly protected capital (lost 5.6% while the market lost 48%) but it **did not make money**.
- A long-only spot bot can only profit when prices rise. In a down year its best case is to sit in cash.
- Walk-forward check: settings were chosen on the first 6 months and confirmed on the last 6 months; the 4h version was the least-bad in both halves (about -3% each).

## Files
- `backtest_results/summary.json`, `trades.csv`, `equity_curve.csv`
- Re-run: `python -m tools.download_data --days 365 && python -m tools.backtest --days 365`
