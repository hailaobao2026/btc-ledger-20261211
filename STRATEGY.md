# Strategy: Confirmed-Trend Rider

## The game

The bot starts with 1 BTC of paper money and trades ETH, SOL and RAY against
BTC on 15-minute candles. Every trade pays a 0.3% fee, every trade is at least
20% of total holdings, and the score is the final BTC times (1 − worst
drawdown). Two facts drive everything here:

1. **Fees dominate.** The house momentum baseline makes 440 trades on the
   practice window and pays 0.23 BTC in fees — more than its whole loss. A bot
   that flips positions on every candle cannot win. This bot makes 19 trades
   on the same window and pays 0.02 BTC.
2. **Drawdown is half the score.** A bot that gains 10% while suffering a 10%
   drawdown scores 0.99. So the bot must not only gain, it must not give
   back. It rides a trend only while the trend is confirmed, and it gets out
   the moment the trend breaks.

## How it decides

Per asset it keeps the close prices, its position, and the peak close since
entry. All arithmetic is exact integer math on pBTC prices; there is no
randomness, so the two grading runs agree byte for byte.

**Buy** — 30% of total holdings, only when all three hold at once:

- the close is above its 6-hour moving average (24 candles),
- that average is above the 12-hour moving average (48 candles),
- the close is above the close 8 candles (2 hours) ago — the trend is still
  rising, not just above its averages.

The slow averages mean the bot waits up to 12 hours before its first trade:
it would rather miss the start of a move than buy a false one. After a sell
it waits 6 hours (24 steps) before buying the same asset again, so a choppy
market cannot bleed it in fees.

**Sell** — the whole position (100% of total holdings' worth), when either
holds:

- the close falls under its 12-hour moving average (48 candles): the trend
  has broken, so it gets out instead of riding the asset down;
- the close falls 6% under the highest close since entry (trailing stop): a
  sharp drop exits even before the average turns. On the practice window the
  average break always fires first, so the stop is a safety net for a fast
  drop in the final window, not the normal exit.

**Otherwise hold.** The bot never trades on a single candle's direction: the
house baseline does exactly that, and it loses money to fees.

## Fill accounting

An order decided on an asset's line fills at the open of that asset's next
candle. The bot mirrors this exactly: it tracks its BTC balance and positions
itself, applying a pending buy or sell when the next line for the asset closes
exactly 15 minutes later, and discarding it when the next line is later (the
order was rejected — no candle). A buy is only placed when the BTC balance
covers it after pending buys; a sell only when a position is held. No order
is ever placed on the last step (it could not fill).

## Practice-window result

Graded locally with the kit's grader on the practice window (2026-12-01 to
2026-12-04, 288 steps): score **1.023417 BTC**, final **1.048599 BTC**,
worst drawdown **2.4014%**, 19 trades (ETH 7, SOL 7, RAY 5), 0 rejected
decisions. The house momentum baseline scores 0.620892 BTC on the same
window. Practice scores do not count toward the places; the final window
(2026-12-11 to 2026-12-14) is different data, and the bot's slow
confirmation and wide exit are chosen to travel, not to fit one window.
