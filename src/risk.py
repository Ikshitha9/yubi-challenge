"""
Pre-trade risk checks. The strategy proposes a quote; the risk manager approves or cuts it.

Rules (each one is tested as an invariant):
  1. Stale data    : if market data stops updating, quote nothing.
  2. Order size    : no side bigger than max_order_size.
  3. Inventory cap : sizes can never take |inventory| past max_inventory, even if all fills.
  4. Price band    : never bid above / offer below the market price, never quote further
                     than max_quote_distance typical moves away. A crossed quote is rejected.
  5. Kill switch   : if the loss from the best PnL so far is too big, only quotes that
                     reduce inventory are allowed, for halt_steps steps.
"""

from dataclasses import dataclass

from models import Quote, make_quote


@dataclass
class RiskLimits:
    max_inventory: int = 20               # hard position limit (units)
    max_order_size: int = 5               # largest size on one side of a quote
    max_quote_distance: float = 10.0      # furthest a quote may sit from the price, in typical moves
    max_drawdown_fraction: float = 0.05   # kill switch: loss from peak / (max_inventory * price)
    halt_steps: int = 500                 # how long the kill switch stays on
    max_stale_steps: int = 0              # missed data updates tolerated before we stop quoting


class RiskManager:
    def __init__(self, limits=None):
        self.limits = limits or RiskLimits()
        self.last_timestamp = None
        self.stale_count = 0
        self.peak_pnl = 0.0
        self.halt_left = 0
        self.trips = 0  # how many times the kill switch fired

    def update(self, timestamp, pnl, price):
        """Call once per tick, before check(): tracks stale data and the kill switch."""
        if self.last_timestamp is not None and timestamp <= self.last_timestamp:
            self.stale_count += 1
        else:
            self.stale_count = 0
            self.last_timestamp = timestamp

        if self.halt_left > 0:
            self.halt_left -= 1
            if self.halt_left == 0:
                self.peak_pnl = pnl  # fresh start after the pause
            return
        self.peak_pnl = max(self.peak_pnl, pnl)
        loss_limit = self.limits.max_drawdown_fraction * self.limits.max_inventory * price
        if self.peak_pnl - pnl > loss_limit:
            self.halt_left = self.limits.halt_steps
            self.trips += 1

    @property
    def is_stale(self):
        return self.stale_count > self.limits.max_stale_steps

    @property
    def is_halted(self):
        return self.halt_left > 0

    def check(self, quote, price, sigma, inventory):
        """Return the approved version of `quote` (possibly with sides removed or shrunk)."""
        if self.is_stale:
            return Quote()
        limits = self.limits
        bid, ask = quote.bid, quote.ask
        bid_size = min(quote.bid_size, limits.max_order_size, limits.max_inventory - inventory)
        ask_size = min(quote.ask_size, limits.max_order_size, limits.max_inventory + inventory)

        band = limits.max_quote_distance * sigma
        if bid is None or not (price - band <= bid <= price):
            bid_size = 0
        if ask is None or not (price <= ask <= price + band):
            ask_size = 0
        if bid_size > 0 and ask_size > 0 and bid >= ask:
            bid_size = ask_size = 0  # crossed quote: reject it entirely

        if self.is_halted:  # reduce-only
            bid_size = min(bid_size, max(0, -inventory))
            ask_size = min(ask_size, max(0, inventory))

        return make_quote(bid, ask, bid_size, ask_size)
