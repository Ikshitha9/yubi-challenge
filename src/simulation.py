"""Runs market makers on a market path and measures how they did."""

import math
import statistics
import time

from market import Market

# How many steps after a fill we look to judge if that fill was good or bad.
MARKOUT_HORIZON = 20

# Sample evaluation data. "path" goes to data.generate_path, "market" goes to Market.
# Agent parameters were tuned ONLY on the first three, with seeds 0-19.
SCENARIOS = {
    "calm": dict(path=dict(news_prob=0.0)),
    "normal": dict(path=dict(news_prob=0.01)),
    "toxic": dict(path=dict(news_prob=0.03, news_move=3.0), market=dict(informed_arrival=0.9)),
    # Never used for tuning: new conditions and new kinds of adversary.
    # Not a new market: the normal market with every price x100, to check the agent is scale-free.
    "price_x100": dict(path=dict(news_prob=0.01, start_price=10_000, volatility=5.0, news_move=200)),
    "high_vol": dict(path=dict(news_prob=0.01, volatility=0.15)),
    "slow_news": dict(path=dict(news_prob=0.01, news_duration=100)),
    "jump_news": dict(path=dict(news_prob=0.01, news_duration=1)),
    "feed_outage": dict(path=dict(news_prob=0.01, outage_prob=0.005, outage_length=10)),
    "bait": dict(path=dict(news_prob=0.01), market=dict(bait_prob=0.02)),
    "camouflage": dict(path=dict(news_prob=0.01), market=dict(camouflage=0.3)),
}
TRAINING_SCENARIOS = ("calm", "normal", "toxic")
TOXIC_TRADERS = ("informed", "sniper")  # traders who know more than we do


def run_simulation(agents, path, seed, **market_params):
    """
    Run one or more market makers together on one market path.
    With several agents they compete: each trade goes to the best price.
    Returns {agent name: results}.
    """
    by_name = {agent.name: agent for agent in agents}
    if len(by_name) != len(agents):
        raise ValueError("agent names must be unique")

    market = Market(path, seed, **market_params)
    records = {
        name: {"fills": [], "pnl_path": [], "latencies_ns": [], "max_abs_inventory": 0}
        for name in by_name
    }

    last_quotes = {}
    true_prices = [market.price]  # includes any push from bait, unlike path.prices
    for _ in range(market.steps):
        seen_price, seen_time = market.visible()
        quotes = {}
        for agent in agents:
            book = _rival_book(last_quotes, agent.name) if len(agents) > 1 else None
            start = time.perf_counter_ns()
            quotes[agent.name] = agent.quote(seen_price, seen_time, book)
            records[agent.name]["latencies_ns"].append(time.perf_counter_ns() - start)
        last_quotes = quotes

        for fill in market.match(quotes):
            by_name[fill.agent].on_fill(fill)
            records[fill.agent]["fills"].append(fill)

        market.step()
        true_prices.append(market.price)
        for agent in agents:
            record = records[agent.name]
            record["max_abs_inventory"] = max(record["max_abs_inventory"], abs(agent.inventory))
            record["pnl_path"].append(agent.pnl(market.price))  # valued at the TRUE price

    return {name: _summarize(records[name], by_name[name], true_prices) for name in by_name}


def _rival_book(quotes, own_name):
    """(best bid, best ask) shown by the other agents last tick. None where nobody quoted."""
    bids = [q.bid for name, q in quotes.items() if name != own_name and q.bid is not None]
    asks = [q.ask for name, q in quotes.items() if name != own_name and q.ask is not None]
    return (max(bids) if bids else None, min(asks) if asks else None)


def _summarize(record, agent, prices):
    fills, pnl_path = record["fills"], record["pnl_path"]
    markouts = _markouts(fills, prices)
    risk = getattr(agent, "risk", None)
    return {
        "pnl": pnl_path[-1] if pnl_path else 0.0,
        "sharpe": _sharpe(pnl_path),
        "max_drawdown": _max_drawdown(pnl_path),
        "max_abs_inventory": record["max_abs_inventory"],
        "fills": len(fills),
        "toxic_fills": sum(1 for f in fills if f.trader in TOXIC_TRADERS),
        "markouts": markouts,
        "kill_switch_trips": risk.trips if risk else 0,
        "latencies_ns": record["latencies_ns"],
    }


def _markouts(fills, prices):
    """
    Markout = how much a fill earned once the price had MARKOUT_HORIZON steps to move.
    Positive = good trade for us, negative = we were picked off (adverse selection).
    Totals per trader type.
    """
    totals = {"noise": 0.0, "informed": 0.0, "decoy": 0.0, "sniper": 0.0, "bait": 0.0}
    for fill in fills:
        future_price = prices[min(fill.step + MARKOUT_HORIZON, len(prices) - 1)]
        direction = 1 if fill.side == "buy" else -1
        totals[fill.trader] += direction * (future_price - fill.price)
    return totals


def _sharpe(pnl_path):
    """
    Sharpe ratio of the whole run: mean profit per step / its standard deviation * sqrt(steps).
    It is not a yearly Sharpe, so the numbers are bigger than the usual 1-3.
    """
    changes = [b - a for a, b in zip([0.0] + pnl_path[:-1], pnl_path)]
    if len(changes) < 2:
        return 0.0
    std = statistics.pstdev(changes)
    if std == 0:
        return 0.0
    return statistics.mean(changes) / std * math.sqrt(len(changes))


def _max_drawdown(pnl_path):
    """Largest drop from a previous profit peak."""
    peak = 0.0
    worst = 0.0
    for pnl in pnl_path:
        peak = max(peak, pnl)
        worst = max(worst, peak - pnl)
    return worst
