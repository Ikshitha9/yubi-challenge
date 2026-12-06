# Adversarial Market-Making Agent

My solution for Problem 3 of the Yubi Engineering Campus Challenge.

The agent quotes a bid and an ask, earns the spread from normal traders, and tries not to get
picked off by traders who know more than it does. I test it in a small simulated market,
alone and against other market makers, and on a replayed price file.

## How to run

One command builds everything, runs all the tests, then runs the benchmark:

```bash
make run
```

The tests run inside `docker build`, so the build fails if any test fails. The benchmark
itself takes about 30 seconds.

To see the tests one by one:

```bash
make test
```

Without Docker you only need Python 3.12. There are no packages to install:

```bash
python3 src/main.py
python3 -m unittest discover -s tests -v
```

To replay your own prices, pass a CSV file with a `price` column:

```bash
python3 src/main.py --data my_prices.csv
```

Other options:

| Flag | Default | What it does |
|---|---|---|
| `--runs` | 20 | number of random seeds per scenario |
| `--steps` | 5000 | steps per simulated run |
| `--first-seed` | 1000 | first seed. I tuned on seeds 0-19, so 1000 and up is data the agent has not seen |
| `--data` | none | replay this CSV instead of the simulated scenarios |

## Reading the results

- PnL is the mean over the seeds, and ± is its standard error. The naive maker's numbers swing a
  lot because it never manages its inventory.
- Run Sharpe is the mean profit per step ÷ its standard deviation × √steps, over the whole run.
  It is not a yearly Sharpe, so the numbers are bigger than the usual 1 to 3.
- `price_x100` is the normal market with every price ×100. It checks that the agent does not
  depend on the price level. It is not a separate market.
- In the tournament the plain naive maker almost never trades, because Naive-tight always quotes
  a better price.
- Bait pushes the price with a burst of trades, then trades back while the price is still pushed.
  A decoy is a wrong-way trade that an informed trader pays for with one extra real trade.

## How it works

```
data.py   generate_path() or load_csv()  ->  MarketPath (prices, what informed traders know, feed)
                                                   |
main.py   for each scenario and seed               v
            simulation.run_simulation(agents, path)
                each step:
                  1. every agent sees the latest price (old price if the feed is down)
                     and the best rival quotes from the last step
                  2. agent.quote()  ->  strategy proposes  ->  risk.py approves or cuts
                  3. market.match() ->  traders trade against the best prices
                  4. agent.on_fill() for every trade
                then: PnL ± standard error, run Sharpe, drawdown, inventory, toxic fills, kill-switch trips
```

## Files

```
src/
  models.py      Quote, Fill and MarketPath
  data.py        simulated price paths, and CSV loading
  market.py      matches traders against the best quotes (noise, informed, decoy, sniper, bait)
  risk.py        stale data, order size, inventory cap, price band, kill switch
  agents.py      NaiveMarketMaker (baseline) and AdversarialMarketMaker (my agent)
  simulation.py  runs agents on a path, computes the numbers, lists the scenarios
  main.py        prints the three result tables
data/
  sample_prices.csv   5001 prices (5000 steps) for the replay test
tests/                unit tests, edge cases, and invariants checked on every step
Dockerfile            pinned Python image, runs the tests while building
Makefile              make run / make test
```

## The agent in short

Every price the agent uses is measured in typical moves (sigma), which it estimates from the
prices it sees, so the same settings work at any price level or volatility.

1. **Spread:** 1.5 sigma on each side in a quiet market.
2. **Inventory skew:** if it is long it lowers both quotes, and if short it raises them.
3. **Toxicity:** it looks at two things. Are recent trades all on one side, and is the price
   moving further than normal noise would explain? It checks the price over a short window
   and a long one. The stronger signal becomes the "pressure".
4. **Defence:** as pressure grows, the spread widens. Past a threshold it stops quoting the
   side that would get hit.
5. **Competition:** if a rival shows a tighter spread, it quotes slightly better. It never
   does this on the risky side, and it never goes tighter than 0.75 sigma.
6. **Risk checks:** these run on every quote:
   - no quotes on stale data
   - order size limit
   - inventory limit of 20 units
   - never bid above or offer below the price
   - a kill switch that only allows reducing the position after a big loss

## Plugging in another agent

Any object with these four things can trade in the market or in the tournament:

```python
name                                # unique name
quote(price, timestamp, book=None)  # return a Quote; book = (best rival bid, best rival ask) or None
on_fill(fill)                       # called for each of your trades
pnl(price)                          # cash + inventory * price
```

## About the sample CSV

`data/sample_prices.csv` comes from the same generator with settings I never used for
tuning: price around 2500, volatility 1.5, news starting on about 1.5% of quiet steps
and moving the price 50 over 30 steps (seed 777).

When a CSV is replayed, informed traders are modelled differently from the simulation. They
know the price 20 rows ahead, and they trade whenever that move is bigger than 10 typical
moves. That means they can trade before the price starts to move at all.
