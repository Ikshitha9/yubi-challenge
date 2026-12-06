"""Small data types shared by every module."""

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Quote:
    """
    What a market maker shows the market for one step.

    bid / ask = price we are willing to buy / sell at (None = not quoting that side).
    bid_size / ask_size = how many units we are willing to trade at that price.
    """

    bid: Optional[float] = None
    ask: Optional[float] = None
    bid_size: int = 0
    ask_size: int = 0


@dataclass
class Fill:
    """One trade between a market maker and a trader."""

    step: int
    agent: str         # name of the market maker that traded
    side: str          # "buy" = the market maker bought, "sell" = the market maker sold
    price: float
    trader: str        # "noise", "informed", "decoy", "sniper" or "bait"


@dataclass
class MarketPath:
    """
    All market data for one run, prepared before the run starts.

    prices[t]  : true price at step t (one more entry than there are steps).
    targets[t] : price informed traders expect at step t, or None when they know nothing.
    feed[t]    : index of the price market makers can see at step t.
                 feed[t] < t means the data feed is down and they see an old price.
    """

    prices: List[float]
    targets: List[Optional[float]]
    feed: List[int]

    @property
    def steps(self):
        return len(self.targets)


def make_quote(bid, ask, bid_size, ask_size):
    """Build a clean Quote: a side with no size or a non-positive price is simply not quoted."""
    bid_ok = bid is not None and bid_size > 0 and bid > 0
    ask_ok = ask is not None and ask_size > 0 and ask > 0
    return Quote(
        bid=bid if bid_ok else None,
        ask=ask if ask_ok else None,
        bid_size=bid_size if bid_ok else 0,
        ask_size=ask_size if ask_ok else 0,
    )
