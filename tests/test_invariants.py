"""
System invariants, checked on every step of many runs, including stress markets and tournaments.

1. Risk ceiling     : |inventory| never exceeds max_inventory.
2. Valid quotes     : prices positive and finite, sizes match prices, bid < ask.
3. Price band       : our bid <= seen price <= our ask, and both within the band.
4. No over-fills    : a quote side is never filled for more units than it offered.
5. Kill switch      : while halted, |inventory| never grows.
6. Stale data       : when the feed has not updated, we quote nothing.
7. Exact accounting : cash and inventory always equal a replay of every fill.
8. Determinism      : the same seed always gives the same result.
9. Resilience       : under toxic flow and against rivals the agent beats the naive baseline.
"""

import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agents import AdversarialMarketMaker, NaiveMarketMaker  # noqa: E402
from data import generate_path, load_csv  # noqa: E402
from market import Market  # noqa: E402
from risk import RiskLimits  # noqa: E402
from simulation import SCENARIOS, run_simulation  # noqa: E402

# Every adversary at once, much harsher than any benchmark scenario.
STRESS = dict(
    path=dict(news_prob=0.2, news_move=5.0, volatility=0.5, outage_prob=0.02),
    market=dict(informed_arrival=1.0, noise_arrival=1.0, bait_prob=0.05, camouflage=0.2),
)
ALL_MARKETS = {**SCENARIOS, "stress": STRESS}
SAMPLE_CSV = os.path.join(os.path.dirname(__file__), "..", "data", "sample_prices.csv")

# Seeds never used for tuning (tuning used seeds 0-19).
TEST_SEEDS = range(2000, 2003)


def build(name, seed, steps=3000):
    scenario = ALL_MARKETS[name]
    path = generate_path(seed, steps=steps, **scenario.get("path", {}))
    return path, Market(path, seed, **scenario.get("market", {}))


def best_rivals(quotes, own):
    bids = [q.bid for n, q in quotes.items() if n != own and q.bid is not None]
    asks = [q.ask for n, q in quotes.items() if n != own and q.ask is not None]
    return (max(bids) if bids else None, min(asks) if asks else None)


def run_checked(test, agents, market):
    """Run agents in one market while asserting every per-step invariant. Returns all fills."""
    by_name = {a.name: a for a in agents}
    all_fills, last_quotes, last_seen = [], {}, None
    for _ in range(market.steps):
        seen_price, seen_time = market.visible()
        quotes = {}
        for agent in agents:
            book = best_rivals(last_quotes, agent.name) if len(agents) > 1 else None
            q = quotes[agent.name] = agent.quote(seen_price, seen_time, book)

            # 2. Valid quotes
            for price, size in ((q.bid, q.bid_size), (q.ask, q.ask_size)):
                if price is None:
                    test.assertEqual(size, 0)
                else:
                    test.assertTrue(math.isfinite(price) and price > 0)
                    test.assertGreater(size, 0)
            if q.bid is not None and q.ask is not None:
                test.assertLess(q.bid, q.ask)

            if isinstance(agent, AdversarialMarketMaker):
                # 3. Price band
                band = agent.risk.limits.max_quote_distance * agent.sigma(seen_price)
                if q.bid is not None:
                    test.assertTrue(seen_price - band <= q.bid <= seen_price)
                if q.ask is not None:
                    test.assertTrue(seen_price <= q.ask <= seen_price + band)
                # 6. Stale data
                if last_seen is not None and seen_time <= last_seen:
                    test.assertEqual((q.bid, q.ask), (None, None))
        last_quotes, last_seen = quotes, seen_time

        before = {a.name: a.inventory for a in agents}
        fills = market.match(quotes)

        # 4. No over-fills
        for name, q in quotes.items():
            test.assertLessEqual(sum(f.agent == name and f.side == "buy" for f in fills), q.bid_size)
            test.assertLessEqual(sum(f.agent == name and f.side == "sell" for f in fills), q.ask_size)

        for f in fills:
            by_name[f.agent].on_fill(f)
        all_fills.extend(fills)

        for agent in agents:
            if isinstance(agent, AdversarialMarketMaker):
                # 1. Risk ceiling
                test.assertLessEqual(abs(agent.inventory), agent.risk.limits.max_inventory)
                # 5. Kill switch: reduce-only
                if agent.risk.is_halted:
                    test.assertLessEqual(abs(agent.inventory), abs(before[agent.name]))
        market.step()
    return all_fills


def rivals():
    return [NaiveMarketMaker(), NaiveMarketMaker(half_spread_bps=5, name="Naive-tight"),
            AdversarialMarketMaker()]


class TestInvariants(unittest.TestCase):
    def test_invariants_hold_alone_in_every_market(self):
        for name in ALL_MARKETS:
            for seed in TEST_SEEDS:
                with self.subTest(market=name, seed=seed):
                    run_checked(self, [AdversarialMarketMaker()], build(name, seed)[1])

    def test_invariants_hold_in_tournaments(self):
        for name in ("normal", "toxic", "feed_outage", "stress"):
            for seed in TEST_SEEDS:
                with self.subTest(market=name, seed=seed):
                    two_of_ours = [AdversarialMarketMaker(), AdversarialMarketMaker(name="Adversarial-2")]
                    run_checked(self, rivals() + two_of_ours[1:], build(name, seed)[1])

    def test_invariants_hold_on_csv_replay(self):
        path = load_csv(SAMPLE_CSV)
        run_checked(self, rivals(), Market(path, 2000))

    def test_risk_ceiling_holds_for_any_limit(self):
        for limit in (1, 3, 10):
            for seed in TEST_SEEDS:
                with self.subTest(limit=limit, seed=seed):
                    agent = AdversarialMarketMaker(quote_size=5, limits=RiskLimits(max_inventory=limit))
                    run_checked(self, [agent], build("stress", seed)[1])

    def test_kill_switch_fires_under_stress(self):
        agent = AdversarialMarketMaker(limits=RiskLimits(max_drawdown_fraction=0.01))
        run_checked(self, [agent], build("stress", 2000)[1])
        self.assertGreater(agent.risk.trips, 0)

    def test_accounting_matches_replay_of_fills(self):
        agent = AdversarialMarketMaker()
        _, market = build("normal", 2100, steps=5000)
        fills = run_checked(self, [agent], market)
        buys = [f.price for f in fills if f.side == "buy"]
        sells = [f.price for f in fills if f.side == "sell"]
        self.assertEqual(agent.inventory, len(buys) - len(sells))
        self.assertAlmostEqual(agent.cash, sum(sells) - sum(buys), places=6)

    def test_garbage_price_feed_never_breaks_the_agent(self):
        rng = random.Random(42)
        agent = AdversarialMarketMaker()
        feed = [100.0, float("nan"), 150.0, 0.0, 1e-9, 1e9, -1.0, float("inf"), 100.0, 99.0]
        for t in range(3000):
            q = agent.quote(rng.choice(feed), rng.choice([t, t, t - 5]))
            if q.bid is not None and q.ask is not None:
                self.assertLess(q.bid, q.ask)
            for p in (q.bid, q.ask):
                self.assertTrue(p is None or (math.isfinite(p) and p > 0))

    def test_same_seed_gives_same_result(self):
        runs = []
        for _ in range(2):
            path, _ = build("toxic", 2200)
            result = run_simulation(rivals(), path, 2200, **SCENARIOS["toxic"]["market"])
            for r in result.values():
                r.pop("latencies_ns")
            runs.append(result)
        self.assertEqual(runs[0], runs[1])


class TestResilience(unittest.TestCase):
    def mean_pnl(self, scenario, make_agents, seeds=TEST_SEEDS):
        """Mean PnL of every agent over `seeds`: {agent name: mean PnL}."""
        totals = {}
        sc = ALL_MARKETS[scenario]
        for seed in seeds:
            path = generate_path(seed, steps=5000, **sc.get("path", {}))
            for name, r in run_simulation(make_agents(), path, seed, **sc.get("market", {})).items():
                totals[name] = totals.get(name, 0.0) + r["pnl"] / len(seeds)
        return totals

    def solo(self, scenario):
        naive = self.mean_pnl(scenario, lambda: [NaiveMarketMaker()])["Naive"]
        ours = self.mean_pnl(scenario, lambda: [AdversarialMarketMaker()])["Adversarial"]
        return naive, ours

    def test_toxic_flow_costs_far_less_than_naive(self):
        naive, ours = self.solo("toxic")
        self.assertGreater(ours, 0.5 * naive)  # losses cut by more than half

    def test_profitable_in_normal_market(self):
        self.assertGreater(self.solo("normal")[1], 0)

    def test_beats_naive_under_every_adversary(self):
        for name in ("high_vol", "slow_news", "feed_outage", "bait", "camouflage", "stress"):
            with self.subTest(market=name):
                naive, ours = self.solo(name)
                self.assertGreater(ours, naive)

    def test_wins_the_tournament_in_a_normal_market(self):
        pnl = self.mean_pnl("normal", rivals, seeds=range(2000, 2010))
        self.assertGreater(pnl["Adversarial"], 0)
        self.assertGreater(pnl["Adversarial"], pnl["Naive-tight"])

    def test_same_results_at_any_price_level(self):
        normal = self.solo("normal")[1]
        scaled = self.solo("price_x100")[1]
        self.assertAlmostEqual(scaled / 100, normal, delta=0.05 * abs(normal) + 1.0)


if __name__ == "__main__":
    unittest.main()
