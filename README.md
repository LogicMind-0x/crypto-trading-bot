# Crypto trading bot (Bitget, long + short, 1x)

24/7 bot that scans BTC, ETH and SOL on Bitget and trades 20-hour breakouts in the
direction of the 4h trend, long or short, on USDT-M futures at 1x (no leverage).
Exits on an ATR stop-loss that trails once the trade is in profit.

**Status:** Backtested (Step 2). Run in `paper` or `demo` mode only.

## Safety rails (config.yaml > risk)
- Max 2% of equity at risk per trade, max 30% of equity in one coin, max 3 positions
- Pause new entries for the day after a 5% daily loss
- Close everything and halt after a 15% drawdown from peak (needs human review)
- No leverage: 1x isolated margin on futures (spot long-only if `allow_short: false`)
- After a halt, review then run `python -m tools.reset_halt`
- Live mode refuses to start without `I_APPROVE_REAL_MONEY=yes`

## Layout
- `bot/strategy.py` entry and exit signals
- `bot/risk.py` position sizing and safety rails
- `bot/exchange.py` Bitget client and paper/demo/live broker
- `bot/main.py` main loop, logs to `logs/trades.csv` and `logs/bot.log`
- `tests/test_offline.py` offline checks (`python -m tests.test_offline`)

See `SETUP_GUIDE.md` to get running.

## Backtest
See `BACKTEST_RESULTS.md`. Long + short: +16.3% over a year where buy-and-hold lost 48% (17.8% max drawdown).

## Plan
1. Set up base (repo, Bitget demo key, server)
2. Backtest on 1 year of Bitget data and tune <- done
3. Paper/demo trade for 2 to 4 weeks with daily reports
4. Go live small (INR 10k to 20k) after approval, then scale
