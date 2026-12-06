"""Unit tests for the risk manager."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from models import Quote  # noqa: E402
from risk import RiskLimits, RiskManager  # noqa: E402

SIGMA = 0.05


def normal_quote(size=2):
    return Quote(bid=99.9, ask=100.1, bid_size=size, ask_size=size)


class TestRiskManager(unittest.TestCase):
    def test_normal_quote_passes_unchanged(self):
        risk = RiskManager()
        risk.update(timestamp=1, pnl=0.0, price=100.0)
        self.assertEqual(risk.check(normal_quote(), 100.0, SIGMA, inventory=0), normal_quote())

    def test_stale_data_blocks_all_quotes(self):
        risk = RiskManager()
        risk.update(5, 0.0, 100.0)
        risk.update(5, 0.0, 100.0)  # no new data
        self.assertTrue(risk.is_stale)
        self.assertEqual(risk.check(normal_quote(), 100.0, SIGMA, 0), Quote())
        risk.update(6, 0.0, 100.0)  # data is back
        self.assertFalse(risk.is_stale)

    def test_order_size_is_capped(self):
        risk = RiskManager(RiskLimits(max_order_size=3))
        risk.update(1, 0.0, 100.0)
        q = risk.check(normal_quote(size=100), 100.0, SIGMA, 0)
        self.assertEqual((q.bid_size, q.ask_size), (3, 3))

    def test_inventory_cap_shrinks_and_removes_sides(self):
        risk = RiskManager(RiskLimits(max_inventory=20))
        risk.update(1, 0.0, 100.0)
        self.assertEqual(risk.check(normal_quote(), 100.0, SIGMA, inventory=19).bid_size, 1)
        self.assertIsNone(risk.check(normal_quote(), 100.0, SIGMA, inventory=20).bid)
        self.assertIsNone(risk.check(normal_quote(), 100.0, SIGMA, inventory=-20).ask)

    def test_quotes_through_the_price_are_rejected(self):
        risk = RiskManager()
        risk.update(1, 0.0, 100.0)
        q = risk.check(Quote(bid=100.2, ask=99.8, bid_size=2, ask_size=2), 100.0, SIGMA, 0)
        self.assertEqual(q, Quote())

    def test_quotes_far_from_the_price_are_rejected(self):
        risk = RiskManager(RiskLimits(max_quote_distance=10.0))
        risk.update(1, 0.0, 100.0)
        far = Quote(bid=100.0 - 11 * SIGMA, ask=100.0 + 11 * SIGMA, bid_size=2, ask_size=2)
        self.assertEqual(risk.check(far, 100.0, SIGMA, 0), Quote())

    def test_crossed_quote_is_rejected(self):
        risk = RiskManager()
        risk.update(1, 0.0, 100.0)
        crossed = Quote(bid=100.0, ask=100.0, bid_size=2, ask_size=2)
        self.assertEqual(risk.check(crossed, 100.0, SIGMA, 0), Quote())

    def test_kill_switch_allows_only_reducing_inventory(self):
        risk = RiskManager(RiskLimits(max_inventory=20, max_drawdown_fraction=0.05))
        risk.update(1, 50.0, 100.0)    # new peak
        risk.update(2, -60.0, 100.0)   # loss of 110 > 0.05 * 20 * 100 = 100
        self.assertTrue(risk.is_halted)
        self.assertEqual(risk.trips, 1)
        long_q = risk.check(normal_quote(), 100.0, SIGMA, inventory=1)
        self.assertIsNone(long_q.bid)          # may not buy more
        self.assertEqual(long_q.ask_size, 1)   # may sell what it holds, no more
        self.assertEqual(risk.check(normal_quote(), 100.0, SIGMA, inventory=0), Quote())

    def test_kill_switch_releases_after_the_pause(self):
        risk = RiskManager(RiskLimits(halt_steps=3))
        risk.update(1, 0.0, 100.0)
        risk.update(2, -1000.0, 100.0)
        self.assertTrue(risk.is_halted)
        for t in range(3, 6):
            risk.update(t, -1000.0, 100.0)
        self.assertFalse(risk.is_halted)
        risk.update(6, -1000.0, 100.0)  # peak was reset, so the old loss does not re-trip it
        self.assertFalse(risk.is_halted)


if __name__ == "__main__":
    unittest.main()
