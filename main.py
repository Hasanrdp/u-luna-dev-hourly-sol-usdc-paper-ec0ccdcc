"""Second-Wave Capitulation Ladder: hourly SOL/USDC paper-trading bot.

Cash is the default. The bot only spends on three causal signals, all
computed from bars already seen (orders fill at the next bar's open):

1. Capitulation dip (main sleeve): an asset down at least 3.5% over 12h
   or 2.8% over 6h, whose latest hour is no longer in free fall
   (better than -2.5%), is bought in one near-cap tranche (24% of
   equity, inside the 25% weight cap). No averaging down: a falling
   knife gets one decision, then a stop.
2. Trend sleeve: if nothing is held and SOL is up more than 1.5% over
   12h, the three strongest 6h movers that have not already run more
   than 4% are bought at 15% each so an uptrend final window is not
   watched from cash while buy-and-hold runs away.
3. Pace filler: the guardrail needs at least 8 trades in a 72-bar
   final window. If confirmed trades fall behind a 18/36/54-bar pace
   schedule, one small 6% momentum scalp is taken with tight exits.

Exits are per position: take-profit, stop-loss, a trailing exit once
a position has been up 2% and gives back 1.2% from its peak close,
and a time stop. Fills are never assumed: a buy is registered only
when the position actually appears in the account, a sell only when
it disappears, so a rejected order (slippage, weight, cash) simply
retries or cools down instead of corrupting the bookkeeping.
Deterministic: no clock, no environment, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# symbol -> list of closes (ints, protocol price scale; ratios only)
HISTORY = {}
# symbol -> {"kind", "since", "peak", "entry"} for confirmed positions
META = {}
# symbol -> kind for buys sent last bar, awaiting confirmation
PENDING_BUY = {}
# symbols with a sell sent last bar, awaiting confirmation
PENDING_SELL = set()
# symbol -> first seq it may be bought again
COOLDOWN = {}
TRADES = 0

# kind -> (take_profit, stop_loss, max_hold_bars, size_of_equity, slippage_bps)
RULES = {
    "dip": (0.03, 0.05, 36, 0.24, 300),
    "trend": (0.025, 0.025, 36, 0.15, 200),
    "fill": (0.012, 0.012, 8, 0.06, 150),
}
MAX_POSITIONS = 4
TRAIL_ARM = 0.02
TRAIL_GIVEBACK = 0.012
COOLDOWN_BARS = 4


def ret(symbol, bars):
    """Close-to-close return over `bars` hours, or None without history."""
    h = HISTORY.get(symbol, [])
    if len(h) <= bars or h[-1 - bars] <= 0:
        return None
    return h[-1] / h[-1 - bars] - 1.0


def reconcile(state):
    """Fold last bar's orders into META/TRADES using the real account."""
    global TRADES
    for symbol, (kind, decision_close) in list(PENDING_BUY.items()):
        if symbol in state.positions:
            # Entry reference is the decision bar's close: the fill is the
            # next bar's open, far closer to it than that bar's close, so
            # take-profit/stop distances are measured from the real entry.
            close = state.close(symbol) or decision_close
            META[symbol] = {
                "kind": kind,
                "since": state.seq,
                "peak": max(decision_close, close),
                "entry": decision_close,
            }
            TRADES += 1
        else:  # rejected: brief cooldown, then the signal may re-fire
            COOLDOWN[symbol] = state.seq + 2
        del PENDING_BUY[symbol]
    for symbol in list(PENDING_SELL):
        if symbol not in state.positions:
            META.pop(symbol, None)
            COOLDOWN[symbol] = state.seq + COOLDOWN_BARS
            TRADES += 1
            PENDING_SELL.discard(symbol)
        # still held: sell was rejected; exit logic below retries it
    # A position we never registered (should not happen) gets dip rules.
    for symbol in state.positions:
        if symbol not in META and symbol not in PENDING_BUY:
            close = state.close(symbol) or 0
            META[symbol] = {"kind": "dip", "since": state.seq, "peak": close, "entry": close}


def exit_orders(state):
    orders = []
    for symbol, holding in sorted(state.positions.items()):
        meta = META.get(symbol)
        close = state.close(symbol)
        if meta is None or not close or not meta["entry"]:
            continue
        meta["peak"] = max(meta["peak"], close)
        take_profit, stop_loss, max_hold, _, _ = RULES[meta["kind"]]
        gain = close / meta["entry"] - 1.0
        armed = meta["peak"] / meta["entry"] - 1.0 >= TRAIL_ARM
        trailing = armed and close / meta["peak"] - 1.0 <= -TRAIL_GIVEBACK
        if (
            gain >= take_profit
            or gain <= -stop_loss
            or state.seq - meta["since"] >= max_hold
            or (meta["kind"] != "fill" and trailing)
        ):
            orders.append(
                {
                    "side": "sell",
                    "symbol": symbol,
                    "qty": holding.qty,
                    "max_slippage_bps": 300,
                }
            )
            PENDING_SELL.add(symbol)
    return orders


def buy_order(state, symbol, kind, budget):
    """One buy sized by kind, clipped by cash, weight room and budget."""
    _, _, _, size, slippage = RULES[kind]
    amount = min(int(state.equity * size), state.cash, state.weight_room(symbol), budget)
    if amount < 5_000_000:  # $5 floor, well above the $1 min notional
        return None
    PENDING_BUY[symbol] = (kind, state.close(symbol) or 0)
    return {
        "side": "buy",
        "symbol": symbol,
        "notional_quote_units": amount,
        "max_slippage_bps": slippage,
    }


def entry_orders(state, held_after_exits):
    orders = []
    budget = state.cash  # sell proceeds never fund same-reply buys
    free = [s for s in sorted(state.symbols) if s not in state.positions
            and s not in PENDING_BUY and state.seq >= COOLDOWN.get(s, -1)]

    # 1. Capitulation dips, deepest 6h washout first. The 6h leg alone
    # may fire before 12 bars of history exist; waiting for a full 12h
    # window would blind the bot for the first sixth of a 72-bar final.
    dips = []
    for symbol in free:
        r6, r12, r1 = ret(symbol, 6), ret(symbol, 12), ret(symbol, 1)
        if r6 is None or r1 is None:
            continue
        if (r6 <= -0.028 or (r12 is not None and r12 <= -0.035)) and r1 >= -0.025:
            dips.append((r6, symbol))
    for _, symbol in sorted(dips):
        if held_after_exits + len(orders) >= MAX_POSITIONS:
            break
        order = buy_order(state, symbol, "dip", budget)
        if order:
            orders.append(order)
            budget -= order["notional_quote_units"]
            free.remove(symbol)

    # 2. Trend sleeve, only from a flat book with SOL confirming.
    sol12 = ret("SOL", 12)
    if not orders and held_after_exits == 0 and sol12 is not None and sol12 > 0.015:
        movers = sorted(free, key=lambda s: -(ret(s, 6) or -9.0))
        for symbol in movers[:3]:
            r6 = ret(symbol, 6)
            # Skip extended movers: buying what already ran 4% in 6h is
            # chasing the local top the dip sleeve exists to fade.
            if r6 is None or not 0.004 < r6 <= 0.04:
                continue
            order = buy_order(state, symbol, "trend", budget)
            if order:
                orders.append(order)
                budget -= order["notional_quote_units"]
                free.remove(symbol)

    # 3. Pace filler so a quiet window still clears the 8-trade floor.
    elapsed = state.seq - state.warmup_bars
    pace = 3 if elapsed >= 18 else 0
    pace = 6 if elapsed >= 36 else pace
    pace = 9 if elapsed >= 54 else pace
    if TRADES + len(PENDING_SELL) < pace and held_after_exits + len(orders) < MAX_POSITIONS and free:
        movers = sorted(free, key=lambda s: -(ret(s, 6) or -9.0))
        best = movers[0]
        r6 = ret(best, 6)
        if r6 is not None and r6 > -0.01:
            order = buy_order(state, best, "fill", budget)
            if order:
                orders.append(order)
    return orders


def on_batch(state, batch):
    for bar in batch["bars"]:
        HISTORY.setdefault(bar["symbol"], []).append(int(bar["c"]))
    reconcile(state)
    if state.warming_up:
        return []
    exits = exit_orders(state)
    held_after_exits = len(state.positions) - len(PENDING_SELL & set(state.positions))
    return exits + entry_orders(state, held_after_exits)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
