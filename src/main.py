"""
Entry point.

Usage:
    python src/main.py                               # scenarios + tournament + sample CSV replay
    python src/main.py --data my_prices.csv          # replay your own data ('price' column)
    python src/main.py --runs 50 --first-seed 5000   # any other set of unseen seeds
"""

import argparse
import math
import os
import statistics
import time

from agents import AdversarialMarketMaker, NaiveMarketMaker
from data import generate_path, load_csv
from simulation import SCENARIOS, TRAINING_SCENARIOS, run_simulation

SAMPLE_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "sample_prices.csv")
SOLO_AGENTS = [NaiveMarketMaker, AdversarialMarketMaker]
SCALE_NOTE = "(price_x100 is the normal market with every price x100: a scale check, not a new market)"


def tournament_agents():
    """Competitors trading in the same market at the same time."""
    return [
        NaiveMarketMaker(),
        NaiveMarketMaker(half_spread_bps=5, name="Naive-tight"),  # undercuts everyone
        AdversarialMarketMaker(),
    ]


def main():
    parser = argparse.ArgumentParser(description="Adversarial market-making agent benchmark")
    parser.add_argument("--runs", type=int, default=20, help="runs (seeds) per scenario")
    parser.add_argument("--steps", type=int, default=5000, help="steps per synthetic run")
    parser.add_argument("--first-seed", type=int, default=1000,
                        help="first random seed (parameters were tuned on seeds 0-19, so 1000+ is unseen data)")
    parser.add_argument("--data", help="CSV file with a 'price' column to replay instead of the scenarios")
    args = parser.parse_args()

    seeds = range(args.first_seed, args.first_seed + args.runs)
    print(f"Runs: {args.runs} | seeds: {seeds.start}..{seeds.stop - 1}")
    start = time.perf_counter()
    latencies = []

    if not args.data:
        print(f"\n=== 1. Each agent trading alone ({args.steps} steps per run). "
              f"Tuned only on: {', '.join(TRAINING_SCENARIOS)} ===")
        print_solo_header()
        for name, scenario in SCENARIOS.items():
            make_path = lambda seed, s=scenario: generate_path(seed, steps=args.steps, **s.get("path", {}))
            solo = run_solo(make_path, scenario.get("market", {}), seeds)
            latencies += [ns for r in solo["Adversarial"] for ns in r["latencies_ns"]]
            print_solo_row(name, solo)
        print(SCALE_NOTE)

        print("\n=== 2. Tournament: all agents in the same market, best price wins (mean PnL) ===")
        print_tournament_header()
        for name, scenario in SCENARIOS.items():
            make_path = lambda seed, s=scenario: generate_path(seed, steps=args.steps, **s.get("path", {}))
            print_tournament_row(name, run_tournament(make_path, scenario.get("market", {}), seeds))
        print(SCALE_NOTE)
        print("Naive almost never trades here: Naive-tight always quotes a better price.")

    csv_file = args.data or SAMPLE_CSV
    path = load_csv(csv_file)
    print(f"\n=== 3. Replay of {os.path.basename(csv_file)} ({path.steps} steps; seeds change only the traders) ===")
    print_solo_header()
    solo = run_solo(lambda seed: path, {}, seeds)
    latencies += [ns for r in solo["Adversarial"] for ns in r["latencies_ns"]]
    print_solo_row("alone", solo)
    print_tournament_header()
    print_tournament_row("tournament", run_tournament(lambda seed: path, {}, seeds))

    latencies.sort()
    print(f"\nAdversarial quote latency: p50 {percentile(latencies, 50) / 1000:.2f} us, "
          f"p99 {percentile(latencies, 99) / 1000:.2f} us")
    print(f"Total time: {time.perf_counter() - start:.1f}s")


def run_solo(make_path, market_params, seeds):
    """Each agent trades alone on the same paths. Returns {agent name: [results per seed]}."""
    results = {agent_class.name: [] for agent_class in SOLO_AGENTS}
    for seed in seeds:
        path = make_path(seed)
        for agent_class in SOLO_AGENTS:
            run = run_simulation([agent_class()], path, seed, **market_params)
            results[agent_class.name].append(run[agent_class.name])
    return results


def run_tournament(make_path, market_params, seeds):
    """All tournament agents trade together. Returns {agent name: [results per seed]}."""
    results = {}
    for seed in seeds:
        for name, run in run_simulation(tournament_agents(), make_path(seed), seed, **market_params).items():
            results.setdefault(name, []).append(run)
    return results


def mean(runs, key):
    return statistics.mean(r[key] for r in runs)


def pnl_with_error(runs):
    """Mean PnL and its standard error over the seeds, e.g. '-394.7 ±184.8'."""
    pnls = [r["pnl"] for r in runs]
    error = statistics.stdev(pnls) / math.sqrt(len(pnls)) if len(pnls) > 1 else 0.0
    return f"{statistics.mean(pnls):.1f} ±{error:.1f}"


def print_solo_header():
    print("PnL is the mean over the seeds ± its standard error. Run Sharpe covers the whole run (not yearly).")
    print(f"{'Scenario':<12}{'Naive PnL':>17}{'Ours PnL':>15}{'Ours >0':>9}{'Run Sharpe':>11}"
          f"{'Max DD':>8}{'Max |q|':>8}{'Toxic fills N->O':>18}{'Kills':>7}")


def print_solo_row(name, solo):
    naive, ours = solo["Naive"], solo["Adversarial"]
    toxic = f"{mean(naive, 'toxic_fills'):.0f} -> {mean(ours, 'toxic_fills'):.0f}"
    print(f"{name:<12}{pnl_with_error(naive):>17}{pnl_with_error(ours):>15}"
          f"{sum(r['pnl'] > 0 for r in ours):>6}/{len(ours):<2}{mean(ours, 'sharpe'):>11.2f}"
          f"{mean(ours, 'max_drawdown'):>8.1f}{max(r['max_abs_inventory'] for r in ours):>8}"
          f"{toxic:>18}{mean(ours, 'kill_switch_trips'):>7.1f}")


def print_tournament_header():
    print(f"{'Scenario':<12}{'Naive':>12}{'Naive-tight':>13}{'Adversarial':>13}"
          f"{'Ours fills':>12}{'Ours max |q|':>14}")


def print_tournament_row(name, results):
    ours = results["Adversarial"]
    print(f"{name:<12}{mean(results['Naive'], 'pnl'):>12.1f}{mean(results['Naive-tight'], 'pnl'):>13.1f}"
          f"{mean(ours, 'pnl'):>13.1f}{mean(ours, 'fills'):>12.0f}{max(r['max_abs_inventory'] for r in ours):>14}")


def percentile(sorted_values, p):
    if not sorted_values:
        return 0
    return sorted_values[min(len(sorted_values) - 1, int(len(sorted_values) * p / 100))]


if __name__ == "__main__":
    main()
