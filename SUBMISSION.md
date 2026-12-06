**Submission Header:** Problem 3 – Adversarial Market-Making Agent
**Candidate Name:** Vakkavanthula Ikshitha
**Institution & Roll Identifier:** VIT-AP | 23BCE8893
**GitHub Repository Link:** https://github.com/Ikshitha9/yubi-challenge
**Target Commit Hash:** 4ed5164

## 1. Problem Definition

A market maker earns the spread from uninformed traders. Informed traders make it lose money (adverse selection). The agent must stay profitable, spot that flow, cap its risk and hold up against rivals.

## 2. Solution Approach with Use Case

Use case: automated quoting where some traders know more than we do.

1. `make run` builds, tests, then benchmarks.
2. Nine simulated markets (plus a price ×100 scale check), a tournament against two rivals, and a CSV replay.
3. `--data` replays any CSV.

Trade-offs:
- **Rules, not ML:** few parameters to overfit, and every decision is explainable.
- **Pull one side, not both:** it keeps earning on the safe side.
- **Strategy separate from risk:** limits hold even if the strategy has a bug.

## 3. User Interface Design

A command-line tool that prints three result tables.

## 4. System Architecture & Technical Approach

Data (simulated or CSV) → market → agent → risk manager → market.

All agent prices are in units of σ, its own volatility estimate (from a running average of squared price changes, each capped at 4σ against jumps). With price p and inventory q:

- centre = p − 0.2σq
- flow = net direction of the last 10 fills ÷ 10
- trend = biggest z-score of the price move over the last 6 or 30 steps, ÷ 4
- pressure = whichever of flow and trend is stronger
- half spread = 1.5σ(1 + 2|pressure|)
- if pressure > 0.4 the ask is pulled; if < −0.4 the bid is pulled
- competing: beat a tighter rival by 0.1σ, only on the safe side, never below 0.75σ

The market sends each trade to the best price (ties split at random). Traders: noise, informed (some hiding behind decoys), snipers hitting stale quotes, and pump-and-dump bait.

Fixed-size deques keep updates O(1). Standard library only.

## 5. Invariants, Concurrency & Edge Conditions

Checked on every step, alone, in tournaments and on the CSV:
- |inventory| ≤ 20
- prices finite and > 0, bid < ask
- bid ≤ price ≤ ask, both within 10σ
- no side fills more than it offered
- no quotes on stale data
- while the kill switch is on, |inventory| never grows
- cash equals a replay of all fills
- the same seed gives the same result

Each run is a single-threaded loop. Tests cover a stress market with every adversary at once, limits of 1, 3 and 10, garbage prices and bad CSV rows: 68 tests. Ten injected bugs were all caught.

## 6. Empirical Benchmarks & Performance Metrics

Apple M2, Python 3.12.7. Seeds 1000–1019, 5000 steps each. I tuned only on calm/normal/toxic with seeds 0–19. Quote latency is about 3.4 µs p50; the full benchmark takes about 30 s. ± is the standard error.

|Market|Alone: Naive→Ours|Ours profitable|Tournament: Naive-tight|Tournament: Ours|
|-|-|-|-|-|
|calm|106.8±18.8→123.7±1.8|20/20|47.8|66.7|
|normal|−394.7±184.8→37.0±7.6|17/20|−625.9|67.0|
|toxic|−2689.6±649.5→−197.3±12.3|0/20|−2889.4|−15.6|
|3× volatility|−440.3±283.5→196.5±7.2|20/20|−607.9|−5.1|
|slow news|−1501.9±622.7→−9.3±8.0|6/20|−1864.0|230.6|
|jump news|129.6±76.2→67.0±5.9|20/20|14.5|19.1|
|feed outage|−551.9±255.3→34.9±7.0|16/20|−770.7|67.3|
|bait|−400.5±191.8→23.5±8.6|17/20|−450.1|12.2|
|decoy trades|−350.4±178.4→39.0±8.2|18/20|−634.2|100.3|
|CSV replay|−9280.1±742.3→−3015.4±167.0|0/20|−10603.2|−1642.4|

At 100× the price level, results are exactly 100× normal. Weak spots:
- **Jump news:** it earns less than naive, though within naive's ±76.
- **Bait:** in the tournament it trades a third less and profit falls from 67.0 to 12.2, mostly lost noise income.
- **3× volatility tournament:** it barely trades; Naive-tight's 5bps quote beats its 0.75σ floor.
- **CSV replay:** informed traders act 20 rows early. It loses 67% less than naive, but still loses.

## 7. Trade-Off Analysis & Scalability Limits

- Defences cost volume: in the calm market it trades 25% less than naive but earns more.
- The kill switch caps losses but only allows reducing the position for 500 steps.

At 10× scale:
- Runs are independent, so they can be spread across cores.
- Per-quote work is already O(1).
- Many instruments: one agent each; Rust for the hot path if microseconds matter.

## 8. AI Assistance Audit Log

I used Claude Code (Anthropic) as a coding assistant. Bugs it introduced that I caught and fixed:

1. The trend signal used only 6 price changes for its spread, so noise looked like a trend. Fixed with a z-score against long-run volatility.
2. One fill counted as fully one-sided flow, so the agent never competed in tournaments. Fixed by dividing by the full window.
3. Competing copied the rival's stale price, so it never won. It now copies the rival's distance from the price.
4. Bait and decoy traders handed the agent free money, so it earned more under attack. Bait now pushes the price; decoys cost the trader the spread.
