"""
Market data sources. Both return a MarketPath.

generate_path() -> synthetic market: random walk + news events + optional feed outages.
load_csv()      -> replay any price history from a CSV file (out-of-sample data).
"""

import csv
import math
import random

from models import MarketPath


def generate_path(
    seed,
    steps=5000,
    start_price=100.0,
    volatility=0.05,      # normal random move per step
    news_prob=0.01,       # chance that news starts on a step
    news_move=2.0,        # total price move caused by one news event
    news_duration=20,     # steps the news move takes (1 = an instant jump)
    outage_prob=0.0,      # chance a data-feed outage starts on a step
    outage_length=10,     # steps an outage lasts
):
    """Synthetic market. Informed traders know where each news move will end."""
    price_rng = random.Random(seed)
    outage_rng = random.Random(seed + 7)  # separate, so outages never change the price path

    prices = [start_price]
    targets = []
    feed = []
    news_left = 0
    drift = 0.0
    outage_left = 0
    last_seen = 0

    for t in range(steps):
        # News: the price will drift by news_move over the next news_duration steps.
        if news_left == 0 and price_rng.random() < news_prob:
            direction = price_rng.choice([1, -1])
            news_left = news_duration
            drift = direction * news_move / news_duration

        if news_left > 0:
            targets.append(prices[t] + drift * news_left)  # where informed traders know it is going
            step_drift = drift
            news_left -= 1
        else:
            targets.append(None)
            step_drift = 0.0

        # Feed outage: market makers keep seeing the last price from before the outage.
        if outage_left == 0 and outage_rng.random() < outage_prob:
            outage_left = outage_length
        if outage_left > 0:
            outage_left -= 1
        else:
            last_seen = t
        feed.append(last_seen)

        prices.append(max(0.01, prices[t] + step_drift + price_rng.gauss(0, volatility)))

    return MarketPath(prices, targets, feed)


def load_csv(path, horizon=20, min_move_sigmas=10.0):
    """
    Replay a price history from a CSV file that has a 'price' column (other columns are ignored).

    Rows with a missing, non-numeric, infinite or non-positive price are skipped.
    Informed traders are modelled as knowing the price `horizon` rows ahead, and only
    trading when that move is big (at least `min_move_sigmas` typical moves).
    """
    prices = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "price" not in reader.fieldnames:
            raise ValueError(f"{path}: the CSV needs a 'price' column")
        for row in reader:
            try:
                price = float(row["price"])
            except (TypeError, ValueError):
                continue
            if math.isfinite(price) and price > 0:
                prices.append(price)

    if len(prices) < 50:
        raise ValueError(f"{path}: need at least 50 valid prices, found {len(prices)}")

    sigma = typical_move(prices)
    steps = len(prices) - 1
    targets = []
    for t in range(steps):
        future = prices[min(t + horizon, steps)]
        targets.append(future if abs(future - prices[t]) >= min_move_sigmas * sigma else None)
    return MarketPath(prices, targets, list(range(steps)))


def typical_move(prices):
    """Size of a normal one-step price move (median absolute change, scaled to a std dev)."""
    changes = sorted(abs(b - a) for a, b in zip(prices, prices[1:]))
    if not changes:
        return 1e-9
    median = changes[len(changes) // 2]
    return max(median / 0.6745, 1e-9 * max(prices))
