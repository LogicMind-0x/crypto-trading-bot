# Crypto trading bot (Bitget, long + short, 1x)

Trades BTC, ETH and SOL on Bitget USDT-M futures at 1x (no leverage), long or short, with a
daily momentum strategy: once a day each coin is compared with its price 14, 28, 56 and 112
days ago, and the votes set the direction and size. Shorts are half size, calmer coins get
bigger positions, and there is no per-trade stop: positions change when the trend changes.

A second paper account (`bot/combined.py`, paper only) runs next to it with its own 1,150 USDT. It adds
a market-neutral part: each day it ranks the 30 most traded coins by momentum, closeness to the 90-day
high and funding, buys the strongest and shorts the weakest. State is in `combined/` on `bot-state`.
Turn it off with `combined.enabled: false`. A high event risk pauses its new trades; a bullish or
bearish news bias does not, because that would leave it one-sided.

The first strategy (hourly breakouts) is still in the code: set `strategy_mode: hourly_breakout`.

**Status:** Backtested (Step 2). Run in `paper` or `demo` mode only.

## Safety rails (config.yaml > risk)
- Max 30% of equity in one coin, max 100% in total. (2% risk per trade applies to `hourly_breakout` only)
- Pause new entries for the day after a 5% daily loss
- Close everything and halt after a 20% drawdown from peak (needs human review)
- No leverage: 1x isolated margin on futures (spot long-only if `allow_short: false`)
- After a halt, review then run `python -m tools.reset_halt`
- Live mode refuses to start without `I_APPROVE_REAL_MONEY=yes`

## Layout
- `bot/momentum.py` daily momentum strategy (current)
- `bot/strategy.py` hourly breakout entry and exit signals
- `bot/risk.py` position sizing and safety rails
- `bot/exchange.py` Bitget client and paper/demo/live broker
- `bot/main.py` main loop, logs to `logs/trades.csv` and `logs/bot.log`
- `tests/test_offline.py` offline checks (`python -m tests.test_offline`, `python -m tests.test_momentum`, `python -m tests.test_combined`)

See `SETUP_GUIDE.md` to get running.

## Backtest
See `BACKTEST_RESULTS.md`. Re-run with `python -m tools.backtest_momentum`.

## Plan
1. Set up base (repo, Bitget demo key, server)
2. Backtest on 1 year of Bitget data and tune <- done
3. Paper/demo trade for 2 to 4 weeks with daily reports
4. Go live small (INR 10k to 20k) after approval, then scale

## Hourly runs by Claude (no server)
A Claude scheduled task runs every hour:
1. `eval "$(tools/hourly_prepare.sh)"` installs deps and restores saved state from the `bot-state` branch.
2. Claude reads the important global news and writes `python -m tools.write_news --bias N --event-risk normal|high --summary ...`.
   Bias <= -1 blocks new longs, >= +1 blocks new shorts, high event risk blocks all new entries.
3. `tools/hourly_run.sh` runs one bot pass, writes `latest_report.md`, and pushes state back to `bot-state`.

Mode is `demo` when `BITGET_API_KEY` is set in the environment, otherwise `paper`. The hourly script refuses `live`.
In `daily_momentum` mode the first run after 00:00 UTC (5:30 AM IST) rebalances. Later runs check the
safety rails and retry anything the news filter or daily pause blocked. No stop order sits on the
exchange in this mode, so protection between runs depends on the next hourly run.

In `hourly_breakout` mode the bot replays every candle since the last run for exits, and in demo/live it
keeps a reduce-only stop-loss order on Bitget so positions are protected between runs.
The news factor is a judgement filter and is not part of the backtest.
