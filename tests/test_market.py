"""Unit tests for the market (matching and trader behaviour)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import generate_path  # noqa: E402
from market import Market  # noqa: E402
from models import Quote  # noqa: E402


def around(price, half=0.1, size=2):
    return Quote(bid=price - half, ask=price + half, bid_size=size, ask_size=size)


class TestMatching(unittest.TestCase):
    def test_no_quote_means_no_fills(self):
        market = Market(generate_path(1, 2000, news_prob=0.2), 1, informed_arrival=1.0, noise_arrival=1.0)
        for _ in range(market.steps):
            self.assertEqual(market.match({"a": Quote()}), [])
            market.step()

    def test_quote_size_is_never_exceeded(self):
        market = Market(generate_path(2, 2000, news_prob=0.2), 2, informed_arrival=1.0,
                        noise_arrival=1.0, bait_prob=0.1)
        for _ in range(market.steps):
            quotes = {"a": around(market.price, 0.01, size=1), "b": around(market.price, 0.01, size=1)}
            fills = market.match(quotes)
            for name in quotes:
                self.assertLessEqual(sum(f.agent == name and f.side == "buy" for f in fills), 1)
                self.assertLessEqual(sum(f.agent == name and f.side == "sell" for f in fills), 1)
            market.step()

    def test_fills_happen_at_quoted_prices(self):
        market = Market(generate_path(3, 2000, news_prob=0.05), 3)
        for _ in range(market.steps):
            quotes = {"a": around(market.price)}
            for f in market.match(quotes):
                self.assertEqual(f.price, quotes["a"].bid if f.side == "buy" else quotes["a"].ask)
            market.step()

    def test_best_price_wins(self):
        market = Market(generate_path(4, 2000, news_prob=0.0), 4)
        for _ in range(market.steps):
            quotes = {"wide": around(market.price, 0.2), "tight": around(market.price, 0.1)}
            for f in market.match(quotes):
                self.assertEqual(f.agent, "tight")
            market.step()

    def test_equal_prices_share_the_flow(self):
        market = Market(generate_path(5, 3000, news_prob=0.0), 5)
        counts = {"a": 0, "b": 0}
        for _ in range(market.steps):
            q = around(market.price)
            for f in market.match({"a": q, "b": q}):
                counts[f.agent] += 1
            market.step()
        self.assertGreater(min(counts.values()), 0.4 * sum(counts.values()))


class TestTraders(unittest.TestCase):
    def test_informed_traders_never_trade_without_an_edge(self):
        market = Market(generate_path(6, 1000, news_prob=0.5), 6, noise_arrival=0.0, informed_arrival=1.0)
        for _ in range(market.steps):
            fills = market.match({"a": around(market.price, half=50.0)})
            self.assertFalse([f for f in fills if f.trader == "informed"])
            market.step()

    def test_snipers_only_hit_quotes_through_the_true_price(self):
        market = Market(generate_path(7, 1000), 7, noise_arrival=0.0, informed_arrival=0.0)
        for _ in range(market.steps):
            fair = market.match({"a": around(market.price)})
            self.assertFalse([f for f in fair if f.trader == "sniper"])
            stale = Quote(bid=market.price + 0.1, ask=market.price + 0.3, bid_size=1, ask_size=1)
            sniped = market.match({"a": stale})
            self.assertEqual([(f.side, f.trader) for f in sniped], [("buy", "sniper")])
            market.step()

    def test_bait_trades_one_way_then_the_other(self):
        market = Market(generate_path(8, 200, news_prob=0.0), 8, noise_arrival=0.0,
                        bait_prob=1.0, bait_burst=5)
        sides = []
        for _ in range(10):
            sides += [f.side for f in market.match({"a": around(market.price)}) if f.trader == "bait"]
            market.step()
        self.assertEqual(len(sides), 10)
        self.assertEqual(len(set(sides[:5])), 1)
        self.assertEqual(len(set(sides[5:])), 1)
        self.assertNotEqual(sides[0], sides[5])

    def test_bait_pushes_the_price_holds_it_then_it_fades(self):
        path = generate_path(8, 300, news_prob=0.0)
        market = Market(path, 8, noise_arrival=0.0, bait_prob=1.0, bait_burst=5, bait_impact=2.0)
        push = []
        for t in range(150):
            market.match({"a": around(market.price)})
            if t == 0:
                market.bait_prob = 0.0  # only one burst
            market.step()
            push.append(market.price - path.prices[market.t])
            self.assertEqual(market.visible()[0], market.price)  # market makers see the push
        full = 5 * 2.0 * market.sigma
        self.assertAlmostEqual(abs(push[4]), full)                   # 5 trades, 2 typical moves each
        self.assertTrue(all(abs(abs(p) - full) < 1e-9 for p in push[4:9]))  # held while trading back
        self.assertLess(abs(push[30]), 0.2 * full)                    # then it fades
        self.assertLess(abs(push[-1]), 1e-4 * full)

    def test_each_decoy_comes_with_an_extra_real_trade(self):
        path = generate_path(11, 1000, news_prob=0.5)
        market = Market(path, 11, noise_arrival=0.0, informed_arrival=1.0, camouflage=1.0)
        decoys = 0
        for _ in range(market.steps):
            fills = market.match({"a": around(market.price, half=0.001)})
            if path.targets[market.t] is not None:
                trader_buys = path.targets[market.t] > market.price
                real_side = "sell" if trader_buys else "buy"
                self.assertEqual([(f.trader, f.side) for f in fills if f.trader == "decoy"],
                                 [("decoy", "buy" if trader_buys else "sell")])
                self.assertEqual([f.side for f in fills if f.trader == "informed"], [real_side, real_side])
                decoys += 1
            market.step()
        self.assertGreater(decoys, 100)

    def test_feed_outage_freezes_what_market_makers_see(self):
        path = generate_path(9, 3000, outage_prob=0.05, outage_length=10)
        market = Market(path, 9)
        frozen_steps = 0
        for t in range(market.steps):
            seen_price, seen_time = market.visible()
            self.assertLessEqual(seen_time, t)
            if seen_time < t:
                frozen_steps += 1
                self.assertEqual(seen_price, path.prices[seen_time])
            market.step()
        self.assertGreater(frozen_steps, 0)

    def test_same_seed_same_market(self):
        a = Market(generate_path(10, 1000, news_prob=0.05), 10)
        b = Market(generate_path(10, 1000, news_prob=0.05), 10)
        for _ in range(a.steps):
            q = {"a": around(a.price)}
            self.assertEqual(a.match(q), b.match(q))
            a.step()
            b.step()


if __name__ == "__main__":
    unittest.main()
