"""
The market: plays a MarketPath and lets traders trade against one or more market makers.

Every trade goes to the market maker with the best price (ties are split at random).
Each trader trades 1 unit. Trader types:

  noise    -> random direction, less likely to trade at worse prices (good flow).
  informed -> knows where the price is going (from the path) and trades only with an edge.
              With `camouflage`, they sometimes add a decoy trade in the wrong direction to
              hide their real direction, and pay for it with one extra real trade. So a decoy
              costs them only the spread, not their edge.
  sniper   -> instantly trades any quote that is better than the true price
              (stale quotes after a feed outage, or quotes through the market price).
  bait     -> a manipulator (pump and dump): a burst of trades one way that pushes the price,
              then the same number back the other way while the price is still pushed.
              After the burst the push fades. A market maker that keeps quoting into the
              push sells low and buys back high (or the reverse).
"""

import math
import random

from data import typical_move
from models import Fill


class Market:
    def __init__(
        self,
        path,
        seed,
        noise_arrival=0.8,       # chance a noise trader shows up each step
        noise_sensitivity=0.5,   # how fast noise traders lose interest per typical move of distance
        informed_arrival=0.6,    # chance an informed trader shows up when they have information
        camouflage=0.0,          # share of informed trades that are decoys
        sniper_arrival=1.0,      # chance snipers are watching each step
        bait_prob=0.0,           # chance a bait burst starts on a step
        bait_burst=5,            # trades in each half of a bait burst
        bait_impact=2.0,         # how far each bait trade in the push moves the price, in typical moves
        impact_fade=0.1,         # share of the push that fades every step once the burst is over
    ):
        self.path = path
        self.rng = random.Random(seed + 1_000_000)
        self.sigma = typical_move(path.prices)
        self.noise_arrival = noise_arrival
        self.noise_sensitivity = noise_sensitivity
        self.informed_arrival = informed_arrival
        self.camouflage = camouflage
        self.sniper_arrival = sniper_arrival
        self.bait_prob = bait_prob
        self.bait_burst = bait_burst
        self.bait_impact = bait_impact
        self.impact_fade = impact_fade

        self.t = 0
        self.bait_left = 0
        self.bait_buys_first = True
        self.impact = 0.0        # how far bait has pushed the price away from the path right now
        self.impacts = [0.0]     # the push on every step so far

    @property
    def steps(self):
        return self.path.steps

    @property
    def price(self):
        """True market price right now (the path plus any push from bait)."""
        return self._price_at(self.t)

    def visible(self):
        """(price, timestamp) the market makers can see. During a feed outage this is old data."""
        seen = self.path.feed[self.t]
        return self._price_at(seen), seen

    def _price_at(self, t):
        if self.impacts[t] == 0.0:
            return self.path.prices[t]
        return max(0.01, self.path.prices[t] + self.impacts[t])

    def step(self):
        self.t += 1
        if self.bait_left == 0:
            self.impact *= 1 - self.impact_fade  # the bait is done, so its push fades away
        self.impacts.append(self.impact)

    def match(self, quotes):
        """
        quotes: {agent name: Quote}. Traders arrive and trade against the best quotes.
        A quote side is never filled for more units than its size. Returns the list of fills.
        """
        left = {
            name: {"buy": q.bid_size if q.bid is not None else 0,
                   "sell": q.ask_size if q.ask is not None else 0}
            for name, q in quotes.items()
        }
        fills = []
        rng, price = self.rng, self.price

        def best(mm_side):
            return self._best(quotes, left, mm_side)

        def trade(name, mm_side, trader):
            q = quotes[name]
            left[name][mm_side] -= 1
            fills.append(Fill(self.t, name, mm_side, q.bid if mm_side == "buy" else q.ask, trader))

        # 1. Snipers: free money from any quote better than the true price.
        if rng.random() < self.sniper_arrival:
            name = best("sell")
            if name is not None and quotes[name].ask < price:
                trade(name, "sell", "sniper")
            name = best("buy")
            if name is not None and quotes[name].bid > price:
                trade(name, "buy", "sniper")

        # 2. Informed trader.
        target = self.path.targets[self.t]
        if target is not None and rng.random() < self.informed_arrival:
            wants_to_buy = target > price
            real_side = "sell" if wants_to_buy else "buy"  # the market maker's side of a real trade

            def maker_with_edge():
                name = best(real_side)
                if name is None:
                    return None
                q = quotes[name]
                return name if (q.ask < target if wants_to_buy else q.bid > target) else None

            real_trades = 1
            if rng.random() < self.camouflage and maker_with_edge() is not None:
                # Decoy: one trade the wrong way so the flow looks balanced, paid for with one
                # extra real trade. The trader keeps its edge and loses only the spread. It only
                # bothers when someone is quoting the side it really wants.
                decoy_side = "buy" if wants_to_buy else "sell"
                name = best(decoy_side)
                if name is not None:
                    trade(name, decoy_side, "decoy")
                real_trades = 2
            for _ in range(real_trades):
                name = maker_with_edge()
                if name is not None:
                    trade(name, real_side, "informed")

        # 3. Noise trader.
        if rng.random() < self.noise_arrival:
            wants_to_buy = rng.random() < 0.5
            accept = rng.random()
            if wants_to_buy:
                name = best("sell")
                if name is not None and accept < self._fill_chance(quotes[name].ask - price):
                    trade(name, "sell", "noise")
            else:
                name = best("buy")
                if name is not None and accept < self._fill_chance(price - quotes[name].bid):
                    trade(name, "buy", "noise")

        # 4. Bait manipulator (pump and dump).
        if self.bait_left == 0 and self.bait_prob > 0 and rng.random() < self.bait_prob:
            self.bait_left = 2 * self.bait_burst
            self.bait_buys_first = rng.random() < 0.5
        if self.bait_left > 0:
            first_half = self.bait_left > self.bait_burst
            buying = self.bait_buys_first if first_half else not self.bait_buys_first
            self.bait_left -= 1
            mm_side = "sell" if buying else "buy"
            name = best(mm_side)
            if name is not None:
                trade(name, mm_side, "bait")
            if first_half:
                # The push moves the price even if no market maker filled the trade (the bait
                # trades on other venues too). Trading back does not undo it: the push fades later.
                self.impact += (1 if buying else -1) * self.bait_impact * self.sigma

        return fills

    def _best(self, quotes, left, mm_side):
        """Name of the market maker with the best price on one side that still has size."""
        names = [n for n in quotes if left[n][mm_side] > 0]
        if not names:
            return None
        if mm_side == "buy":  # traders selling look for the highest bid
            top = max(quotes[n].bid for n in names)
            tied = [n for n in names if quotes[n].bid == top]
        else:                 # traders buying look for the lowest ask
            top = min(quotes[n].ask for n in names)
            tied = [n for n in names if quotes[n].ask == top]
        return tied[0] if len(tied) == 1 else self.rng.choice(tied)

    def _fill_chance(self, distance):
        """Chance a noise trader accepts a price `distance` away from the true price."""
        return min(1.0, math.exp(-self.noise_sensitivity * distance / self.sigma))
