# BTC Ledger bot: a confirmed-trend rider with a trailing stop, in Python 3.13
# with the standard library only.
#
# The protocol (agent-fun/btc-ledger/v1), one JSON object per line each way:
#   In:  {"asset":"ETH","t":<close, ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}
#        Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit.
#        Each 15-minute step sends one line per asset, ETH, SOL, RAY in order.
#   Out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
#        N a whole number from 20 to 100 (percent of total holdings).
#   Read lines until end of input, then exit. Deterministic: integer math only.
#
# The idea, in one paragraph: the score is final BTC times (1 - worst drawdown),
# and every trade pays 0.3%, so the bot trades rarely and only on a confirmed
# trend. Per asset it rides an uptrend (close above a fast moving average, the
# fast average above a slow one, and the close still rising over the last hour)
# with a fixed 30% of total holdings, and it gets out the moment the trend
# breaks (close under the fast average) or the position gives back 3% from its
# peak close. After a sell it waits 2 hours before buying that asset again, so
# a choppy market cannot bleed it in fees. It tracks its own BTC balance and
# positions exactly, mirroring the replay's fills, so it never asks for a buy
# it cannot afford and never sells what it does not hold.
#
# Fill accounting (mirrors the replay's rules): an order decided on an asset's
# line fills at the open of that asset's next candle, i.e. when the next line
# for the asset closes exactly 15 minutes later. A buy's spend leaves the BTC
# balance at the fill, not before; a sell's proceeds arrive at the fill. When
# the next line is later than 15 minutes, the order was rejected (no candle)
# and nothing changed.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12

# Strategy parameters (chosen on the practice window; see STRATEGY.md).
FAST_N = 24        # fast moving average: 24 candles = 6 hours
SLOW_N = 48       # slow moving average: 48 candles = 12 hours
EXIT_N = 48       # exit moving average: sell when the close falls under it
MOM_N = 8         # momentum lookback: close must be above the close 8 candles ago
BUY_PCT = 30      # percent of total holdings spent per buy
STOP_PCT = 6      # trailing stop: sell when the close is 6% under the peak close
COOLDOWN_STEPS = 24  # steps to wait before re-buying an asset after selling it

HOLD = {"action": "hold"}
ASSETS = ("ETH", "SOL", "RAY")


def after_fee(x):
    return x * 9970 // 10000


def value(qty, price):
    return qty * price // PBTC


class View:
    """One asset's state: price history, position, pending order, cooldown."""

    def __init__(self):
        self.closes = []          # close prices, oldest first
        self.latest = 0           # latest close seen
        self.qty = 0              # position, in 10^-12 units
        self.entry = 0            # fill open of the current position
        self.peak = 0             # highest close since entry
        self.pending = None       # (side, t, amount) or None
        self.cooldown_until = 0   # earliest t at which it may buy again


views = {a: View() for a in ASSETS}
btc = START_PBTC = PBTC


def total_holdings():
    """E: BTC balance plus every position at its latest close, no fee."""
    e = btc
    for a in ASSETS:
        v = views[a]
        if v.qty > 0:
            e += value(v.qty, v.latest)
    return e


def settle(view, asset, t, open_):
    """Apply the fill of the pending order, if this line is the very next step."""
    global btc
    p = view.pending
    view.pending = None
    if p is None:
        return
    side, pt, amount = p
    if t != pt + STEP_MS:
        return  # rejected (no candle at the next step): nothing changed
    if side == "buy":
        q = after_fee(amount) * PBTC // open_
        if q == 0:
            return  # rejected (zero quantity): takes no BTC
        btc -= amount
        view.qty += q
        view.entry = open_
        view.peak = open_
    else:
        gross = value(amount, open_)
        btc += after_fee(gross)
        view.qty -= amount
        if view.qty == 0:
            view.cooldown_until = t + COOLDOWN_STEPS * STEP_MS


def sma(closes, n):
    return sum(closes[-n:]) // n


def decide(line):
    """The decision for one candle line. A line it cannot read is answered hold."""
    global btc
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return HOLD
    if not isinstance(c, dict):
        return HOLD
    asset, t, open_, close = c.get("asset"), c.get("t"), c.get("open"), c.get("close")
    if asset not in views or type(t) is not int:
        return HOLD
    if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
            and isinstance(close, str) and close.isascii() and close.isdigit()):
        return HOLD
    if len(open_) > 20 or len(close) > 20:
        return HOLD
    view = views[asset]
    o, k = int(open_), int(close)
    settle(view, asset, t, o)
    view.closes.append(k)
    view.latest = k
    if view.qty > 0 and k > view.peak:
        view.peak = k
    closes = view.closes

    # Exit first: the trailing stop, then the trend break (close under the exit average).
    if view.qty > 0 and view.pending is None:
        if k * 100 < view.peak * (100 - STOP_PCT):
            return sell(view, asset, k, t)
        if len(closes) >= EXIT_N and k < sma(closes, EXIT_N):
            return sell(view, asset, k, t)
        return HOLD

    # Entry: only on a confirmed uptrend, only when the cooldown has expired.
    if view.qty == 0 and view.pending is None and t >= view.cooldown_until:
        if len(closes) >= SLOW_N:
            fast = sma(closes, FAST_N)
            slow = sma(closes, SLOW_N)
            momentum_ok = MOM_N <= 0 or k > closes[-1 - MOM_N]
            if k > fast and fast > slow and momentum_ok:
                return buy(view, asset, k, t)
    return HOLD


def buy(view, asset, k, t):
    """Buy BUY_PCT of total holdings, if the BTC balance covers it."""
    global btc
    spend = total_holdings() * BUY_PCT // 100
    waiting = sum(v.pending[2] for v in views.values()
                  if v.pending is not None and v.pending[0] == "buy")
    if spend > btc - waiting:
        return HOLD
    view.pending = ("buy", t, spend)
    return {"action": "buy", "pct": BUY_PCT}


def sell(view, asset, k, t):
    """Sell 100% of total holdings' worth: the whole position, whatever it is."""
    want = total_holdings()  # pct 100
    q = want * PBTC // k
    if q == 0 or view.qty == 0:
        return HOLD
    if q > view.qty:
        q = view.qty
    view.pending = ("sell", t, q)
    return {"action": "sell", "pct": 100}


def main():
    """Answer every line on stdin with one decision line on stdout, flushed at
    once, until end of input. An empty line is answered hold, so the bot stays
    in lockstep whatever comes."""
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
