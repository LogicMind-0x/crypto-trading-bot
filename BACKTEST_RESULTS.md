# Backtest results

## Current strategy: daily momentum, 3 coins (added 23 Dec 2026)
Replay of the bot's own code (`python -m tools.backtest_momentum`), 1,150 USDT start, with 0.1% fees,
0.05% slippage and 0.01% funding per 8h on longs. UTC daily candles.

| 20 Dec 2023 to 19 Dec 2026 | |
|---|---|
| Return | +40.9% (1,150 -> 1,620 USDT) |
| Worst drop from a peak | 18.8% |
| Orders | 911 (about 0.8 a day) |

The rules were chosen on Dec 2020 to Dec 2023 from 12 candidates. Position size was then cut to 75%
because full size broke the 20% halt in the later years, so 18.8% is not a safe ceiling. Results move
with the hour of the daily decision. News and intraday moves are not simulated.

The hourly breakout strategy below lost money when tested on earlier years: -45% (2023-24) and
-28% (2024-25) without the halt. Its +16% year was the year it was tuned on.

## Second paper account: combined strategy (added 23 Dec 2026)
Trend strategy above plus the market-neutral part. Binance prices (including coins that later stopped
trading) and real funding, 1,150 USDT, 6 USDT minimum order, 19 Dec 2023 to 30 Nov 2026:

| | 3 coins | Combined, as the bot runs it |
|---|---|---|
| Return | +33.8% | +56.2% |
| Worst drop from a peak | 18.6% | 13.1% |
| Last 12 months or so (from 19 Dec 2025) | +11.8% | -0.8% |

The research version scored +61.9% because it compared momentum across every coin; the bot compares the
30 coins it ranks. About 200 versions were tried in total, so part of this may be luck.

---

# Earlier strategy: hourly breakout
## Results: 19 Dec 2025 to 19 Dec 2026 (1 year, Bitget)

Starting capital 1,150 USDT (about INR 1,00,000). Includes 0.1% fees, 0.05% slippage per fill,
and 0.01% funding per 8h on futures shorts. Coins: BTC, ETH, SOL. No leverage (1x).

## Long + short breakout (1h candles, 4h trend filter)
Enter long when price closes above the prior 20-hour high while the 4h and 200-EMA trends are up;
enter short on a close below the prior 20-hour low while trends are down. Exit only on a
3 x ATR stop-loss that trails at 2.5 x ATR once the trade is 1 ATR in profit. Risk 2% per trade.

| | Bot, no halt | Bot, with 15% halt | Buy and hold (equal BTC/ETH/SOL) |
|---|---|---|---|
| Return | **+16.3%** (1,150 -> 1,337 USDT) | -2.5% (stopped mid-year) | **-47.7%** |
| Worst drawdown | 17.8% | 15.2% | 61.1% |
| Trades | 511 | 291 | 0 |
| Win rate | 29% | 27% | n/a |
| Profit factor | 1.16 | 0.96 | n/a |

- Shorts earned most of the profit (+115 USDT) in this falling year; longs added +13 USDT.
- ETH and SOL were profitable; BTC lost slightly.
- Months: 6 up, 7 down. Best month +11.4% (Aug 2026), worst -5.5% (Mar 2026).
- Each half of the year was also profitable on its own (first half +6.2%, second half +9.5%).

## Honest caveats
- The edge is thin: wins only 29% of the time, and profits come from a few big winners.
- I tested about 36 variants and picked the best, so real results will likely be worse than this.
- One year is a short history, and it was mostly a falling market.
- With the 15% drawdown halt, the bot would have paused for review around mid-year.

## Earlier versions (for reference)
| Version | Return | Max drawdown |
|---|---|---|
| Long only, pullback entries, 1h | -14.2% (halted) | 15.5% |
| Long only, pullback entries, 4h | -5.6% | 7.4% |
| Long + short, pullback entries, 4h | -9.7% (halted) | 15.4% |
| Long only, breakout, 1h | +0.7% | 11.9% |

## Re-run
`python -m tools.download_data --days 365 && python -m tools.backtest --days 365`
