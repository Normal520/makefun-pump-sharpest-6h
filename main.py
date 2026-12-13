"""Pump.fun Paper Sprint (6h): first-cross momentum, bracket exits, pyramiding.

Paper trading only, on the house replay harness (agent-fun/replay/v2). The bot
starts with 10 SOL of paper money; every fill is simulated by the harness.

What the dev window taught (v1 -> v2)
------------------------------------
v1 waited for a coin to "prove" organic demand (many distinct buyers, buy
volume dominating, fresh flow) before buying. On the kit's dev tape that was
systematically buying local tops: ~22% win rate and a clear loss. An event
study of the same tape showed the edge sits in the *first cross* itself: the
first time a fresh coin's real SOL reserves cross ~2 SOL, a +30% take-profit /
-15% stop bracket has positive expectancy, and the more confirmation you wait
for (more buyers, stronger flow), the worse it gets -- confirmation is just
delay at higher prices. Coins that later cross ~40 SOL of real reserves are a
second, rarer sleeve: wider bracket (+100% / -15%), bigger stake, because a
curve that deep is on the completion path and the 1%-of-reserves order cap
finally allows meaningful size.

So v2 trades two first-cross sleeves and nothing else:

* Launch sleeve: first cross of 2 SOL real reserves while the coin is young.
  Small first buy (the cap is 1% of reserves), then modest adds up to a
  small target while price holds up; big pyramiding added at tops and lost.
  Coins whose creator self-bought heavily are skipped while the
  distinct-mint count is ahead of schedule.
  Exit bracket is anchored on the first fill price (+32% take-profit) with the
  stop on average cost (-15%), plus a time stop so dead coins free their slot.
* Runner sleeve: first cross of 40 SOL real reserves, bigger stake, +100%
  take-profit anchored on first fill, -15% stop (wider stops filled far
  through the level on gap-downs in simulation), longer time stop. One of the
  five position slots is reserved for runners so launch trades cannot crowd
  them out.

Guardrails: at most 5 open positions (harness cap), every buy at least
0.0105 SOL (above the 0.01 SOL round-trip floor), buys sized at 90% of the
size cap so a two-slot reserve dip does not reject them, total exposure capped
far below the 10 SOL bankroll (drawdown stays well under 50%), and if filled
distinct mints lag the 20-coin minimum deep into the window the launch cross
threshold steps down. A coin gets one launch trade and at most one runner
trade; no averaging into losers (adds only while price is near/above cost).

Deterministic: no clock, no environment, no randomness; decisions depend only
on the hello/batch stream, in event order.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- launch sleeve -----------------------------------------------------------
LAUNCH_CROSS_SOL = 2.0        # first cross of real reserves (SOL)
LAUNCH_MAX_REAL_SOL = 4.5     # above this the cross moment has passed
LAUNCH_MAX_AGE_SLOTS = 300    # only young coins (~2 min)
LAUNCH_FIRST_BUY_SOL = 0.03
LAUNCH_TARGET_SOL = 0.05      # pyramid up to this total cost
LAUNCH_ADD_WINDOW_SLOTS = 150
LAUNCH_ADD_MIN_GAIN = 0.97    # only add while price holds near/above avg cost
LAUNCH_TAKE_PROFIT = 1.32     # vs first fill price
LAUNCH_STOP_LOSS = 0.85       # vs average cost
LAUNCH_TIME_STOP_SLOTS = 900
LAUNCH_MAX_SLOTS = 4          # reserve one slot for runners
CREATOR_BUY_MAX_SOL = 0.5   # optional filter: skip big creator self-buys
REQUIRE_NO_SELLS = False      # optional filter: skip coins with any sell yet

# --- runner sleeve -----------------------------------------------------------
RUNNER_CROSS_SOL = 40.0
RUNNER_MAX_REAL_SOL = 68.0
RUNNER_FIRST_BUY_SOL = 0.40
RUNNER_TARGET_SOL = 0.40
RUNNER_ADD_WINDOW_SLOTS = 600
RUNNER_ADD_MIN_GAIN = 0.92
RUNNER_TAKE_PROFIT = 2.0      # vs first fill price
RUNNER_STOP_LOSS = 0.85       # vs average cost
RUNNER_TIME_STOP_SLOTS = 1_800

# --- shared ------------------------------------------------------------------
CAP_FRACTION = 0.90           # buy at 90% of the 1%-of-reserves size cap
MIN_BUY_LAMPORTS = int(0.0105 * SOL)   # above the 0.01 SOL round-trip floor
ADD_COOLDOWN_SLOTS = 3
BUY_SLIPPAGE_BPS = 3_000
SELL_SLIPPAGE_BPS = 10_000    # exit certainty beats price on sells
COMPLETE_REAL_SOL = 76.0      # sell before the curve completes / migrates

# --- 20-distinct-mints pacing (filled buys, not orders sent) -----------------
TARGET_DISTINCT = 20
LOOSEN1_SLOT = 8_000         # ~1.3 h in: cross threshold steps down
LOOSEN1_CROSS_SOL = 1.4
LOOSEN2_SLOT = 16_000         # ~2.7 h in: step down again
LOOSEN2_CROSS_SOL = 1.15


class Coin:
    """Per-mint tape state accumulated from the event stream."""

    __slots__ = ("created_slot", "creator", "sells", "creator_sold",
                 "creator_buy_sol", "launch_done", "runner_done")

    def __init__(self, slot, creator):
        self.created_slot = slot
        self.creator = creator
        self.sells = 0
        self.creator_sold = False
        self.creator_buy_sol = 0.0
        self.launch_done = False
        self.runner_done = False


coins = {}            # mint -> Coin
filled_distinct = set()   # mints with at least one filled buy >= round-trip floor
held = {}             # mint -> {sleeve, entry_slot, first_price, last_add_slot}
pending_sell = set()  # mints with a sell already in flight
first_slot = None


def spot_price(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def launch_cross_sol(slot):
    if len(filled_distinct) >= TARGET_DISTINCT or first_slot is None:
        return LAUNCH_CROSS_SOL
    elapsed = slot - first_slot
    if elapsed >= LOOSEN2_SLOT:
        return LOOSEN2_CROSS_SOL
    if elapsed >= LOOSEN1_SLOT:
        return LOOSEN1_CROSS_SOL
    return LAUNCH_CROSS_SOL


def exit_reason(state, mint, slot):
    pos = state.positions.get(mint)
    curve = state.curves.get(mint)
    info = held.get(mint)
    if pos is None or curve is None or info is None or curve.complete:
        return None
    if mint in pending_sell or pos.token_amount <= 0:
        return None
    spot = spot_price(curve)
    avg_cost = pos.cost_lamports / pos.token_amount
    if spot <= 0 or avg_cost <= 0:
        return None
    first_price = info["first_price"] or avg_cost
    age = slot - info["entry_slot"]
    if curve.real_quote_reserves / SOL >= COMPLETE_REAL_SOL:
        return "near-complete"
    if info["sleeve"] == "runner":
        if spot >= first_price * RUNNER_TAKE_PROFIT:
            return "runner-take-profit"
        if spot <= avg_cost * RUNNER_STOP_LOSS:
            return "runner-stop-loss"
        if age >= RUNNER_TIME_STOP_SLOTS:
            return "runner-time-stop"
    else:
        if spot >= first_price * LAUNCH_TAKE_PROFIT:
            return "launch-take-profit"
        if spot <= avg_cost * LAUNCH_STOP_LOSS:
            return "launch-stop-loss"
        if age >= LAUNCH_TIME_STOP_SLOTS:
            return "launch-time-stop"
    return None


def pending_buy_lamports(state, mint):
    total = 0
    for p in state.pending.values():
        if p.order["side"] == "buy" and p.order["mint"] == mint:
            total += int(p.order["quote_lamports"])
    return total


def buy_order(state, mint, want_lamports, free_cash, tx):
    """A buy order sized under the cap, or None if it cannot be sent."""
    cap = int(state.max_buy_lamports(mint) * CAP_FRACTION)
    amount = min(cap, want_lamports)
    if amount < MIN_BUY_LAMPORTS or free_cash < amount + tx:
        return None
    return {"side": "buy", "mint": mint, "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS}


def on_batch(state, batch):
    global first_slot
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot

    touched = []
    seen_touched = set()
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in coins:
                coins[mint] = Coin(e["slot"], e.get("creator"))
        elif kind == "TradeEvent":
            coin = coins.get(mint)
            if coin is None:
                coin = coins[mint] = Coin(e["slot"], e.get("creator"))
            if e["is_buy"]:
                if coin.creator is not None and e["user"] == coin.creator:
                    coin.creator_buy_sol += int(e["quote_amount"]) / SOL
            else:
                coin.sells += 1
                if coin.creator is not None and e["user"] == coin.creator:
                    coin.creator_sold = True
        if mint not in seen_touched:
            seen_touched.add(mint)
            touched.append(mint)

    for f in batch["fills"]:
        if f["side"] == "sell":
            pending_sell.discard(f["mint"])
            if f["status"] == "filled":
                held.pop(f["mint"], None)
        elif f["status"] == "filled":
            if int(f["quote_lamports"]) >= 10_000_000:
                filled_distinct.add(f["mint"])
            info = held.get(f["mint"])
            if info is not None and info["first_price"] is None:
                tokens = int(f["token_amount"])
                if tokens > 0:
                    info["first_price"] = int(f["quote_lamports"]) / tokens
    for mint in list(held):
        if mint not in state.positions and mint not in pending_sell:
            if not any(p.order["mint"] == mint for p in state.pending.values()):
                held.pop(mint, None)

    caps = state.hello["caps"]
    order_cap = caps["max_orders_per_batch"]
    orders = []
    tx = state.tx_fee_lamports()
    free_cash = state.free_cash_lamports()

    # Exits first.
    exiting = set()
    for mint in list(state.positions):
        if len(orders) >= order_cap:
            break
        if exit_reason(state, mint, slot) is not None:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": state.positions[mint].token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            pending_sell.add(mint)
            exiting.add(mint)

    committed = state.committed_position_count()
    launch_open = sum(1 for i in held.values() if i["sleeve"] == "launch")
    cross = launch_cross_sol(slot)

    # Entries and pyramid adds, in the order coins were touched this batch.
    for mint in touched:
        if len(orders) >= order_cap:
            break
        coin = coins.get(mint)
        curve = state.curves.get(mint)
        if coin is None or curve is None or curve.complete:
            continue
        real_sol = curve.real_quote_reserves / SOL
        info = held.get(mint)

        if info is not None and mint not in exiting and mint not in pending_sell:
            # Pyramid add on a held position.
            pos = state.positions.get(mint)
            if pos is None or pos.token_amount <= 0:
                continue
            if slot - info["last_add_slot"] < ADD_COOLDOWN_SLOTS:
                continue
            if info["sleeve"] == "runner":
                target, window, min_gain = (RUNNER_TARGET_SOL,
                                            RUNNER_ADD_WINDOW_SLOTS,
                                            RUNNER_ADD_MIN_GAIN)
            else:
                target, window, min_gain = (LAUNCH_TARGET_SOL,
                                            LAUNCH_ADD_WINDOW_SLOTS,
                                            LAUNCH_ADD_MIN_GAIN)
            if slot - info["entry_slot"] > window:
                continue
            avg_cost = pos.cost_lamports / pos.token_amount
            spot = spot_price(curve)
            if avg_cost <= 0 or spot < avg_cost * min_gain:
                continue
            spent = pos.cost_lamports + pending_buy_lamports(state, mint)
            want = int(target * SOL) - spent
            if want < MIN_BUY_LAMPORTS:
                continue
            order = buy_order(state, mint, want, free_cash, tx)
            if order is not None:
                orders.append(order)
                info["last_add_slot"] = slot
                free_cash -= order["quote_lamports"] + tx
            continue

        if info is not None or mint in state.positions:
            continue

        # Runner sleeve first: rarer and bigger.
        if not coin.runner_done and RUNNER_CROSS_SOL <= real_sol <= RUNNER_MAX_REAL_SOL:
            if committed >= caps["max_open_positions"]:
                continue
            order = buy_order(state, mint, int(RUNNER_FIRST_BUY_SOL * SOL),
                              free_cash, tx)
            if order is not None:
                orders.append(order)
                coin.runner_done = True
                coin.launch_done = True
                held[mint] = {"sleeve": "runner", "entry_slot": slot,
                              "first_price": None, "last_add_slot": slot}
                free_cash -= order["quote_lamports"] + tx
                committed += 1
            continue
        if real_sol > RUNNER_MAX_REAL_SOL:
            coin.runner_done = True

        # Launch sleeve.
        if coin.launch_done:
            continue
        age = slot - coin.created_slot
        if real_sol > LAUNCH_MAX_REAL_SOL or age > LAUNCH_MAX_AGE_SLOTS:
            coin.launch_done = True
            continue
        if real_sol < cross or coin.creator_sold or coin.sells >= 2:
            continue
        # Creator self-buy filter only while distinct-mint pacing is ahead of
        # schedule; when behind, breadth wins over selectivity.
        elapsed = slot - first_slot if first_slot is not None else 0
        pacing_ahead = len(filled_distinct) >= 20 * elapsed / 54_000 + 2
        if pacing_ahead and coin.creator_buy_sol > CREATOR_BUY_MAX_SOL:
            continue
        if REQUIRE_NO_SELLS and coin.sells > 0:
            continue
        if committed >= caps["max_open_positions"] or launch_open >= LAUNCH_MAX_SLOTS:
            continue
        order = buy_order(state, mint, int(LAUNCH_FIRST_BUY_SOL * SOL),
                          free_cash, tx)
        if order is not None:
            orders.append(order)
            coin.launch_done = True
            held[mint] = {"sleeve": "launch", "entry_slot": slot,
                          "first_price": None, "last_add_slot": slot}
            free_cash -= order["quote_lamports"] + tx
            committed += 1
            launch_open += 1

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
