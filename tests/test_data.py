"""Tests for the market data sources (generator and CSV replay)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import generate_path, load_csv, typical_move  # noqa: E402

SAMPLE_CSV = os.path.join(os.path.dirname(__file__), "..", "data", "sample_prices.csv")


def write_csv(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    f.write(text)
    f.close()
    return f.name


class TestGeneratePath(unittest.TestCase):
    def test_lengths_and_positive_prices(self):
        path = generate_path(1, steps=3000, news_prob=0.05, volatility=1.0, start_price=1.0)
        self.assertEqual(len(path.prices), 3001)
        self.assertEqual(len(path.targets), 3000)
        self.assertEqual(len(path.feed), 3000)
        self.assertTrue(all(p > 0 for p in path.prices))

    def test_no_news_means_no_informed_information(self):
        path = generate_path(2, steps=2000, news_prob=0.0)
        self.assertTrue(all(t is None for t in path.targets))

    def test_jump_news_is_known_one_step_before_the_jump(self):
        path = generate_path(3, steps=3000, news_prob=0.01, news_duration=1, news_move=2.0, volatility=0.01)
        for t, target in enumerate(path.targets):
            if target is not None:
                self.assertGreater(abs(path.prices[t + 1] - path.prices[t]), 1.5)

    def test_outages_do_not_change_prices(self):
        plain = generate_path(4, steps=2000)
        with_outages = generate_path(4, steps=2000, outage_prob=0.05)
        self.assertEqual(plain.prices, with_outages.prices)
        self.assertNotEqual(plain.feed, with_outages.feed)

    def test_same_seed_same_path(self):
        self.assertEqual(generate_path(5, 1000).prices, generate_path(5, 1000).prices)


class TestLoadCsv(unittest.TestCase):
    def test_sample_file_loads(self):
        path = load_csv(SAMPLE_CSV)
        self.assertEqual(path.steps, len(path.prices) - 1)
        self.assertTrue(any(t is not None for t in path.targets))

    def test_bad_rows_are_skipped(self):
        rows = ["timestamp,price"] + [f"{i},{100 + i * 0.01}" for i in range(60)]
        rows += ["60,", "61,abc", "62,-5", "63,nan", "64,inf", "65,0"]
        path = load_csv(write_csv("\n".join(rows)))
        self.assertEqual(len(path.prices), 60)

    def test_missing_price_column_is_an_error(self):
        with self.assertRaises(ValueError):
            load_csv(write_csv("time,value\n1,100\n"))

    def test_too_few_rows_is_an_error(self):
        with self.assertRaises(ValueError):
            load_csv(write_csv("price\n100\n101\n"))

    def test_informed_traders_only_know_big_moves(self):
        prices = [100.0 + 0.05 * (i % 2) for i in range(100)] + [110.0] * 50  # one big jump
        path = load_csv(write_csv("price\n" + "\n".join(map(str, prices))))
        known = [t for t, target in enumerate(path.targets) if target is not None]
        self.assertTrue(known)
        self.assertTrue(all(79 <= t < 100 for t in known))  # only the 20 rows before the jump

    def test_typical_move_ignores_a_single_jump(self):
        prices = [100.0 + 0.05 * (i % 2) for i in range(200)] + [150.0]
        self.assertLess(typical_move(prices), 0.1)


if __name__ == "__main__":
    unittest.main()
