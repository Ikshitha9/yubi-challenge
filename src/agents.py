"""
Market-making agents.

Agent interface (anything with these methods can trade in the market or a tournament):
    quote(price, timestamp, book=None) -> Quote
        called once per tick with the latest market data. `book` is (best rival bid,
        best rival ask) from the previous tick, or None when trading alone.
    on_fill(fill)        called for every trade the agent makes
    pnl(price) -> float  cash + inventory valued at `price`
    name                 unique name

NaiveMarketMaker       -> baseline: fixed spread in basis points, no protection.
AdversarialMarketMaker -> our agent. All prices are measured in "typical moves" (sigma),
                          so it behaves the same at any price level or volatility:
    1. Volatility estimate : running average of squared price changes (jumps are capped).
    2. Inventory skew      : shift quotes so inventory drifts back to zero.
    3. Toxicity detection  : two signals combined into one "pressure" score
                               - order-flow imbalance (are traders all on one side?)
                               - price trend over a short and a long window
                                 (is the price moving more than noise explains?)
    4. Spread widening     : quote wider when pressure is high.
    5. Side pulling        : stop quoting the side informed traders would hit.
    6. Competition         : when the market looks safe, beat a better rival price slightly.
    7. Risk manager        : stale data, order size, inventory cap, price band, kill switch.
"""

import math
from collections import deque

from models import Quote
from risk import RiskManager


class BaseMarketMaker:
    """Keeps track of cash and inventory. Subclasses decide the quotes."""

    name = "Base"

    def __init__(self, name=None):
        if name:
            self.name = name
        self.inventory = 0
        self.cash = 0.0

    def quote(self, price, timestamp, book=None) -> Quote:
        raise NotImplementedError

    def on_fill(self, fill):
        if fill.side == "buy":
            self.inventory += 1
            self.cash -= fill.price
        else:
            self.inventory -= 1
            self.cash += fill.price

    def pnl(self, price):
        """Profit = cash + value of current inventory at the market price."""
        return self.cash + self.inventory * price


class NaiveMarketMaker(BaseMarketMaker):
    """Always quotes a fixed spread around the last price it saw."""

    name = "Naive"

    def __init__(self, half_spread_bps=10.0, quote_size=2, name=None):
        super().__init__(name)
        self.half_spread_bps = half_spread_bps
        self.quote_size = quote_size

    def quote(self, price, timestamp, book=None) -> Quote:
        if not _is_valid_price(price):
            return Quote()
        half_spread = price * self.half_spread_bps / 10_000
        return Quote(price - half_spread, price + half_spread, self.quote_size, self.quote_size)


class AdversarialMarketMaker(BaseMarketMaker):
    """Market maker that defends itself against adverse selection and toxic flow."""

    name = "Adversarial"

    def __init__(
        self,
        spread_sigmas=1.5,    # half spread in normal conditions, in typical moves
        skew_sigmas=0.2,      # quote shift per unit of inventory, in typical moves
        quote_size=2,         # units offered on each side
        flow_window=10,       # recent fills used for the order-flow signal
        trend_windows=(6, 30),  # short and long windows of price changes for the trend signal
        trend_scale=4.0,      # trend z-score that counts as "fully toxic"
        widen_factor=2.0,     # spread multiplier at full pressure = 1 + widen_factor
        toxic_threshold=0.4,  # above this pressure, pull the side being hit
        vol_weight=0.05,      # weight of the newest price change in the volatility estimate
        jump_cap=4.0,         # a single price change counts as at most this many typical moves
        min_spread_sigmas=0.75,  # tightest half spread allowed when competing
        compete_below=0.2,    # do not compete on a side once pressure points at it this much
        warmup=10,            # price changes needed before the first quote
        limits=None,          # RiskLimits (defaults if None)
        name=None,
    ):
        super().__init__(name)
        self.spread_sigmas = spread_sigmas
        self.skew_sigmas = skew_sigmas
        self.quote_size = quote_size
        self.trend_scale = trend_scale
        self.widen_factor = widen_factor
        self.toxic_threshold = toxic_threshold
        self.vol_weight = vol_weight
        self.jump_cap = jump_cap
        self.min_spread_sigmas = min_spread_sigmas
        self.compete_below = compete_below
        self.trend_windows = trend_windows
        self.warmup = warmup
        self.risk = RiskManager(limits)

        # +1 = a trader bought from us (we sold), -1 = a trader sold to us (we bought)
        self.recent_flow = deque(maxlen=flow_window)
        self.recent_prices = deque(maxlen=max(trend_windows) + 1)
        self.variance = None
        self.last_price = None
        self.changes_seen = 0

    # ---- market state ----

    def update_volatility(self, price):
        if self.last_price is not None:
            change = price - self.last_price
            if self.variance is not None:
                # Count a jump as at most jump_cap typical moves, so one jump does not
                # make the agent quote far too wide for a long time afterwards.
                cap = self.jump_cap * self.sigma(price)
                change = max(-cap, min(cap, change))
            change_sq = change ** 2
            if self.variance is None:
                self.variance = change_sq
            else:
                self.variance = (1 - self.vol_weight) * self.variance + self.vol_weight * change_sq
            self.changes_seen += 1
        self.last_price = price

    def sigma(self, price):
        """Typical size of one price move. Never below 1 basis point, so the spread is never zero."""
        floor = price * 1e-4
        return floor if self.variance is None else max(math.sqrt(self.variance), floor)

    # ---- toxicity signals (all between -1 and +1, positive = price likely to RISE) ----

    def flow_signal(self):
        """Average direction of recent trader orders. +1 = everyone is buying from us."""
        # Divide by the full window, not by the fills we have: with only a few fills the
        # signal stays small (one single fill is not "100% one-sided flow").
        return sum(self.recent_flow) / self.recent_flow.maxlen

    def trend_signal(self):
        """
        How far the price moved over a short and a long window, in typical moves (a z-score),
        scaled to [-1, +1]. Random noise gives small values; a steady move (news) gives large
        ones. The stronger of the two windows wins.
        """
        prices = self.recent_prices
        if len(prices) < 3:
            return 0.0
        sigma = self.sigma(prices[-1])
        best = 0.0
        for window in self.trend_windows:
            n = min(window, len(prices) - 1)
            z = (prices[-1] - prices[-1 - n]) / (sigma * math.sqrt(n))
            signal = max(-1.0, min(1.0, z / self.trend_scale))
            if abs(signal) > abs(best):
                best = signal
        return best

    def pressure(self):
        """Combined signal: the stronger of the two (keeps its sign)."""
        flow, trend = self.flow_signal(), self.trend_signal()
        return flow if abs(flow) >= abs(trend) else trend

    # ---- quoting ----

    def quote(self, price, timestamp, book=None) -> Quote:
        if not _is_valid_price(price):
            return Quote()  # bad market data -> do not quote at all

        self.risk.update(timestamp, self.pnl(price), price)
        if self.risk.is_stale:
            return Quote()  # old data: do not quote, and do not learn from it

        previous_price = self.last_price
        self.update_volatility(price)
        self.recent_prices.append(price)
        if self.changes_seen < self.warmup:
            return Quote()  # do not quote before we know how volatile the market is

        sigma = self.sigma(price)
        pressure = self.pressure()

        # Inventory skew: long -> lower both quotes (sell more easily), short -> raise them.
        center = price - self.skew_sigmas * sigma * self.inventory

        # Widen the spread as pressure grows. Never bid above or offer below the price.
        half_spread = self.spread_sigmas * sigma * (1 + self.widen_factor * abs(pressure))
        bid = min(center - half_spread, price)
        ask = max(center + half_spread, price)

        # Compete: if a rival quoted a tighter spread, beat it by a little, but only on a side
        # toxic flow is not pointing at, and never tighter than min_spread_sigmas.
        # The book is from the last tick, so we copy the rival's distance from the old price.
        if book is not None and previous_price is not None:
            rival_bid, rival_ask = book
            min_half = self.min_spread_sigmas * sigma
            if rival_bid is not None and pressure > -self.compete_below:  # price not falling
                rival_gap = previous_price - rival_bid
                bid = max(bid, min(price - rival_gap + 0.1 * sigma, price - min_half))
            if rival_ask is not None and pressure < self.compete_below:   # price not rising
                rival_gap = rival_ask - previous_price
                ask = min(ask, max(price + rival_gap - 0.1 * sigma, price + min_half))

        # Pull the side informed traders would hit.
        bid_size = ask_size = self.quote_size
        if pressure > self.toxic_threshold:
            ask_size = 0  # price likely rising -> do not sell
        elif pressure < -self.toxic_threshold:
            bid_size = 0  # price likely falling -> do not buy

        return self.risk.check(Quote(bid, ask, bid_size, ask_size), price, sigma, self.inventory)

    def on_fill(self, fill):
        super().on_fill(fill)
        self.recent_flow.append(-1 if fill.side == "buy" else 1)


def _is_valid_price(price):
    return (
        isinstance(price, (int, float)) and not isinstance(price, bool)
        and math.isfinite(price) and price > 0
    )
