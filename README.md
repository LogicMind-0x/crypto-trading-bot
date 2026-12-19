# Crypto trading bot (Bitget, spot, long-only)

24/7 bot that scans BTC, ETH and SOL on Bitget, enters on two setups
(trend pullback and mean-reversion dip inside an uptrend), and exits with an
ATR stop-loss, ATR take-profit, trailing stop, or trend-break signal.

**Status:** Step 1 scaffold. Not yet backtested. Run in `paper` or `demo` mode only.

## Safety rails (config.yaml > risk)
- Max 2% of equity at risk per trade, max 30% of equity in one coin, max 3 positions
- Pause new entries for the day after a 5% daily loss
- Close everything and halt after a 15% drawdown from peak (needs human review)
- No leverage, no futures, spot only
- Live mode refuses to start without `I_APPROVE_REAL_MONEY=yes`

## Layout
- `bot/strategy.py` entry and exit signals
- `bot/risk.py` position sizing and safety rails
- `bot/exchange.py` Bitget client and paper/demo/live broker
- `bot/main.py` main loop, logs to `logs/trades.csv` and `logs/bot.log`
- `tests/test_offline.py` offline checks (`python -m tests.test_offline`)

See `SETUP_GUIDE.md` to get running.

## Backtest
See `BACKTEST_RESULTS.md`. Long-only version: -5.6% over a year where buy-and-hold lost 48%.

## Plan
1. Set up base (repo, Bitget demo key, server) <- current
2. Backtest on 1 to 2 years of Bitget data and tune
3. Paper/demo trade for 2 to 4 weeks with daily reports
4. Go live small (INR 10k to 20k) after approval, then scale
