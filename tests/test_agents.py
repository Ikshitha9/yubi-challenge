"""Unit and edge-case tests for the market-making agents."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agents import AdversarialMarketMaker, NaiveMarketMaker  # noqa: E402
from models import Fill  # noqa: E402


def make_fill(side, price=100.0):
    return Fill(step=0, agent="test", side=side, price=price, trader="noise")


def hold(agent, units, price=100.0):
    """Give the agent a position as if it had traded `units` at `price` (PnL stays 0)."""
    agent.inventory = units
    agent.cash = -units * price


def warm_up(agent, ticks=16, base=100.0, move=0.05):
    """Feed a quiet market (price bouncing between base and base+move). Returns the next timestamp.
    After this, quoting at `base` gives zero trend and a volatility estimate of `move`."""
    for t in range(ticks):
        agent.quote(base + move * (t % 2), t)
    return ticks


class TestAccounting(unittest.TestCase):
    def test_round_trip_earns_the_spread(self):
        agent = NaiveMarketMaker()
        agent.on_fill(make_fill("buy", 99.9))
        agent.on_fill(make_fill("sell", 100.1))
        self.assertEqual(agent.inventory, 0)
        self.assertAlmostEqual(agent.cash, 0.2)
        self.assertAlmostEqual(agent.pnl(123.0), 0.2)  # flat -> price does not matter

    def test_open_inventory_is_marked_to_market(self):
        agent = NaiveMarketMaker()
        agent.on_fill(make_fill("buy", 100.0))
        self.assertAlmostEqual(agent.pnl(101.0), 1.0)
        self.assertAlmostEqual(agent.pnl(99.0), -1.0)


class TestAdversarialQuoting(unittest.TestCase):
    def test_no_quotes_during_warm_up(self):
        agent = AdversarialMarketMaker()
        q = agent.quote(100.0, 0)
        self.assertIsNone(q.bid)
        self.assertIsNone(q.ask)

    def test_quiet_market_quotes_symmetric_spread_in_sigmas(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        q = agent.quote(100.0, t)
        half = agent.spread_sigmas * 0.05  # sigma of the warm-up market is 0.05
        self.assertAlmostEqual(q.bid, 100.0 - half)
        self.assertAlmostEqual(q.ask, 100.0 + half)
        self.assertEqual((q.bid_size, q.ask_size), (agent.quote_size, agent.quote_size))

    def test_spread_scales_with_price_level(self):
        small, big = AdversarialMarketMaker(), AdversarialMarketMaker()
        q_small = small.quote(100.0, warm_up(small, base=100.0, move=0.05))
        q_big = big.quote(10_000.0, warm_up(big, base=10_000.0, move=5.0))
        self.assertAlmostEqual((q_big.ask - q_big.bid) / (q_small.ask - q_small.bid), 100.0)

    def test_long_inventory_skews_quotes_down(self):
        flat, agent = AdversarialMarketMaker(), AdversarialMarketMaker()
        q_flat = flat.quote(100.0, warm_up(flat))
        t = warm_up(agent)
        hold(agent, 10)
        q = agent.quote(100.0, t)
        self.assertLess(q.bid, q_flat.bid)
        self.assertLess(q.ask, q_flat.ask)
        self.assertGreaterEqual(q.ask, 100.0)  # never offers below the market price

    def test_short_inventory_skews_quotes_up(self):
        flat, agent = AdversarialMarketMaker(), AdversarialMarketMaker()
        q_flat = flat.quote(100.0, warm_up(flat))
        t = warm_up(agent)
        hold(agent, -10)
        q = agent.quote(100.0, t)
        self.assertGreater(q.bid, q_flat.bid)
        self.assertGreater(q.ask, q_flat.ask)
        self.assertLessEqual(q.bid, 100.0)  # never bids above the market price

    def test_mild_pressure_widens_spread(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for side in ["sell", "sell", "sell", "buy", "buy"]:  # flow = +0.1, below the pull threshold
            agent.on_fill(make_fill(side))
        q = agent.quote(100.0, t)
        self.assertIsNotNone(q.bid)
        self.assertIsNotNone(q.ask)
        self.assertGreater(q.ask - q.bid, 2 * agent.spread_sigmas * 0.05)

    def test_one_sided_buying_pulls_ask(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for _ in range(10):
            agent.on_fill(make_fill("sell"))  # traders keep buying from us
        q = agent.quote(100.0, t)
        self.assertIsNone(q.ask)
        self.assertIsNotNone(q.bid)

    def test_one_sided_selling_pulls_bid(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for _ in range(10):
            agent.on_fill(make_fill("buy"))  # traders keep selling to us
        q = agent.quote(100.0, t)
        self.assertIsNone(q.bid)
        self.assertIsNotNone(q.ask)

    def test_a_single_fill_is_not_toxic_flow(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        agent.on_fill(make_fill("sell"))
        q = agent.quote(100.0, t)
        self.assertIsNotNone(q.bid)
        self.assertIsNotNone(q.ask)

    def test_rising_trend_pulls_ask(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for i in range(8):
            q = agent.quote(100.0 + 0.1 * (i + 1), t + i)
        self.assertIsNone(q.ask)
        self.assertIsNotNone(q.bid)

    def test_falling_trend_pulls_bid(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for i in range(8):
            q = agent.quote(100.0 - 0.1 * (i + 1), t + i)
        self.assertIsNone(q.bid)
        self.assertIsNotNone(q.ask)

    def test_slow_drift_is_caught_by_the_long_window(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent, ticks=10)
        for i in range(31):  # +0.03 per step: small next to the noise, but it never stops
            agent.quote(100.0 + 0.03 * i + (0.04 if i % 2 else -0.04), t + i)
        self.assertGreater(agent.trend_signal(), agent.toxic_threshold)

    def test_flat_price_gives_no_trend(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for i in range(8):
            agent.quote(100.0, t + i)
        self.assertEqual(agent.trend_signal(), 0.0)

    def test_one_jump_does_not_blow_up_volatility(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        agent.quote(100.0, t)
        agent.quote(102.0, t + 1)  # a 40-sigma jump
        self.assertLess(agent.sigma(102.0), 2 * 0.05)


class TestCompetition(unittest.TestCase):
    def test_beats_a_tighter_rival(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)  # last price seen: 100.05
        rival_gap = 0.06    # rival quoted 0.06 either side of 100.05
        q = agent.quote(100.0, t, book=(100.05 - rival_gap, 100.05 + rival_gap))
        self.assertGreater(q.bid, 100.0 - rival_gap)
        self.assertLess(q.ask, 100.0 + rival_gap)

    def test_never_tighter_than_min_spread(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        q = agent.quote(100.0, t, book=(100.04, 100.06))  # rival only 0.01 wide
        min_half = agent.min_spread_sigmas * 0.05
        self.assertLessEqual(q.bid, 100.0 - min_half + 1e-12)
        self.assertGreaterEqual(q.ask, 100.0 + min_half - 1e-12)

    def test_does_not_compete_on_the_toxic_side(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        for _ in range(3):
            agent.on_fill(make_fill("sell"))  # pressure +0.3: price may be rising
        q = agent.quote(100.0, t, book=(99.99, 100.11))
        self.assertGreater(q.ask, 100.11 - 0.05)  # did not chase the rival's ask
        self.assertGreater(q.bid, 99.99 - 0.05)   # but did compete on the safe side


class TestEdgeCases(unittest.TestCase):
    BAD_PRICES = [float("nan"), float("inf"), float("-inf"), 0, -5.0, None, "100", True]

    def test_bad_prices_mean_no_quotes(self):
        for agent_class in (NaiveMarketMaker, AdversarialMarketMaker):
            for price in self.BAD_PRICES:
                q = agent_class().quote(price, 0)
                self.assertIsNone(q.bid, f"{agent_class.name} {price!r}")
                self.assertIsNone(q.ask, f"{agent_class.name} {price!r}")
                self.assertEqual((q.bid_size, q.ask_size), (0, 0))

    def test_bad_price_does_not_poison_later_quotes(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        agent.quote(float("nan"), t)
        q = agent.quote(100.0, t + 1)
        self.assertIsNotNone(q.bid)
        self.assertIsNotNone(q.ask)

    def test_repeated_timestamp_stops_quoting(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent)
        self.assertIsNotNone(agent.quote(100.0, t).bid)
        q = agent.quote(100.0, t)  # same timestamp again: the feed is stale
        self.assertIsNone(q.bid)
        self.assertIsNone(q.ask)

    def test_tiny_price_never_gives_negative_quotes(self):
        agent = AdversarialMarketMaker()
        t = warm_up(agent, base=0.05, move=0.0005)
        hold(agent, 20, price=0.05)  # strong skew down at a price close to zero
        q = agent.quote(0.05, t)
        for price in (q.bid, q.ask):
            self.assertTrue(price is None or price > 0)


if __name__ == "__main__":
    unittest.main()
