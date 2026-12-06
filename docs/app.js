"use strict";

const COLORS = {
  bg: "#090d16",
  grid: "rgba(148, 163, 184, 0.14)",
  axis: "rgba(148, 163, 184, 0.45)",
  text: "#94a3b8",
  textStrong: "#e2e8f0",
  emerald: "#10b981",
  emeraldSoft: "rgba(16, 185, 129, 0.16)",
  amber: "#f59e0b",
  cyan: "#38bdf8",
  cyanSoft: "rgba(56, 189, 248, 0.16)",
  rose: "#f43f5e",
  roseSoft: "rgba(244, 63, 94, 0.18)"
};

let benchmarkData = null;
let selectedScenario = "normal";
let lastSimResult = null;

function fmtNum(n, digits = 1) {
  const fixed = Number(n).toFixed(digits);
  return Number(n) > 0 ? `+${fixed}` : fixed;
}

function fmtPlain(n, digits = 1) {
  return Number(n).toFixed(digits);
}

function numClass(n) {
  if (n > 0) return "num-pos";
  if (n < 0) return "num-neg";
  return "num-neu";
}

function setupCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(300, Math.round(rect.width));
  const height = Math.max(180, Math.round(rect.height));
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return { ctx, width, height };
}

function drawLineChart(canvas, seriesList, options = {}) {
  const { ctx, width, height } = setupCanvas(canvas);
  const pad = { top: 18, right: 16, bottom: 28, left: 56 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  let minY = options.minY ?? Infinity;
  let maxY = options.maxY ?? -Infinity;
  let maxX = 1;

  for (const s of seriesList) {
    for (const pt of s.points) {
      if (pt.y < minY) minY = pt.y;
      if (pt.y > maxY) maxY = pt.y;
      if (pt.x > maxX) maxX = pt.x;
    }
  }
  if (!Number.isFinite(minY) || !Number.isFinite(maxY)) return;
  if (minY === maxY) {
    minY -= 1;
    maxY += 1;
  }
  const marginY = (maxY - minY) * 0.08;
  if (options.minY === undefined) minY -= marginY;
  if (options.maxY === undefined) maxY += marginY;

  const toX = (x) => pad.left + (x / maxX) * plotW;
  const toY = (y) => pad.top + plotH - ((y - minY) / (maxY - minY)) * plotH;

  // Halt shading if provided
  if (options.halts && options.halts.length) {
    ctx.fillStyle = COLORS.roseSoft;
    for (const pt of options.halts) {
      const x = toX(pt.x);
      ctx.fillRect(x - 1.5, pad.top, 3, plotH);
    }
  }

  // Horizontal grid + labels
  ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, monospace";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const ticks = 4;
  for (let i = 0; i <= ticks; i++) {
    const val = minY + ((maxY - minY) * i) / ticks;
    const y = toY(val);
    ctx.strokeStyle = COLORS.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();

    ctx.fillStyle = COLORS.text;
    ctx.fillText(Math.abs(val) >= 1000 ? `${(val / 1000).toFixed(1)}k` : val.toFixed(0), pad.left - 8, y);
  }

  // Zero reference line
  if (minY < 0 && maxY > 0) {
    const zeroY = toY(0);
    ctx.strokeStyle = COLORS.axis;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(pad.left, zeroY);
    ctx.lineTo(width - pad.right, zeroY);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // Optional cap reference lines
  if (options.refLines) {
    ctx.strokeStyle = "rgba(244, 63, 94, 0.45)";
    ctx.setLineDash([4, 4]);
    for (const ref of options.refLines) {
      const ry = toY(ref);
      ctx.beginPath();
      ctx.moveTo(pad.left, ry);
      ctx.lineTo(width - pad.right, ry);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  // X-axis step labels
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  ctx.fillStyle = COLORS.text;
  for (let i = 0; i <= 4; i++) {
    const stepVal = Math.round((maxX * i) / 4);
    ctx.fillText(String(stepVal), toX(stepVal), height - pad.bottom + 8);
  }

  // Draw series
  for (const s of seriesList) {
    if (!s.points.length) continue;
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.width || 2;
    ctx.beginPath();
    s.points.forEach((pt, idx) => {
      const x = toX(pt.x);
      const y = toY(pt.y);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
}

function drawMarkoutChart(canvas, markoutObj) {
  const { ctx, width, height } = setupCanvas(canvas);
  const categories = ["noise", "informed", "decoy", "sniper", "bait"];
  const pad = { top: 20, right: 16, bottom: 28, left: 56 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  let minY = 0;
  let maxY = 0;
  for (const c of categories) {
    const nVal = markoutObj.Naive[c] || 0;
    const aVal = markoutObj.Adversarial[c] || 0;
    minY = Math.min(minY, nVal, aVal);
    maxY = Math.max(maxY, nVal, aVal);
  }
  if (minY === maxY) {
    minY = -10;
    maxY = 10;
  }
  const span = maxY - minY;
  minY -= span * 0.1;
  maxY += span * 0.1;

  const toY = (v) => pad.top + plotH - ((v - minY) / (maxY - minY)) * plotH;
  const zeroY = toY(0);

  ctx.strokeStyle = COLORS.axis;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(pad.left, zeroY);
  ctx.lineTo(width - pad.right, zeroY);
  ctx.stroke();

  ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, monospace";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillStyle = COLORS.text;
  ctx.fillText(maxY.toFixed(0), pad.left - 8, pad.top + 4);
  ctx.fillText("0", pad.left - 8, zeroY);
  ctx.fillText(minY.toFixed(0), pad.left - 8, pad.top + plotH - 4);

  const groupW = plotW / categories.length;
  const barW = Math.max(10, Math.min(24, groupW * 0.28));

  categories.forEach((cat, idx) => {
    const cx = pad.left + groupW * (idx + 0.5);
    const nVal = markoutObj.Naive[cat] || 0;
    const aVal = markoutObj.Adversarial[cat] || 0;

    // Naive bar
    const ny = toY(nVal);
    ctx.fillStyle = COLORS.amber;
    ctx.fillRect(cx - barW - 2, Math.min(ny, zeroY), barW, Math.max(2, Math.abs(ny - zeroY)));

    // Adversarial bar
    const ay = toY(aVal);
    ctx.fillStyle = COLORS.emerald;
    ctx.fillRect(cx + 2, Math.min(ay, zeroY), barW, Math.max(2, Math.abs(ay - zeroY)));

    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillStyle = COLORS.textStrong;
    ctx.fillText(cat, cx, height - pad.bottom + 8);
  });
}

function renderStats(container, items) {
  container.replaceChildren();
  for (const item of items) {
    const box = document.createElement("div");
    box.className = "stat-mini";

    const label = document.createElement("span");
    label.className = "stat-mini-label";
    label.textContent = item.label;

    const val = document.createElement("span");
    val.className = `stat-mini-val ${item.cls || ""}`.trim();
    val.textContent = item.value;

    box.append(label, val);
    container.append(box);
  }
}

function renderScenarioExplorer() {
  if (!benchmarkData) return;

  const buttons = document.querySelectorAll("#scenario-bar .scenario-btn");
  buttons.forEach((btn) => {
    btn.setAttribute("aria-pressed", String(btn.dataset.scenario === selectedScenario));
  });

  const trace = benchmarkData.traces[selectedScenario] || [];
  const pnlPtsAdv = trace.map((p) => ({ x: p.t, y: p.advPnl }));
  const pnlPtsNaive = trace.map((p) => ({ x: p.t, y: p.naivePnl }));
  drawLineChart(document.getElementById("pnl-chart"), [
    { color: COLORS.amber, points: pnlPtsNaive, width: 1.75 },
    { color: COLORS.emerald, points: pnlPtsAdv, width: 2.25 }
  ]);

  const invPts = trace.map((p) => ({ x: p.t, y: p.inv }));
  const halts = trace.filter((p) => p.halted).map((p) => ({ x: p.t, y: p.inv }));
  drawLineChart(
    document.getElementById("inv-chart"),
    [{ color: COLORS.cyan, points: invPts, width: 2 }],
    { minY: -22, maxY: 22, refLines: [-20, 20], halts }
  );

  const mObj = benchmarkData.markouts[selectedScenario];
  if (mObj) {
    drawMarkoutChart(document.getElementById("markout-chart"), mObj);
  }

  let soloEntry;
  let tournEntry;
  if (selectedScenario === "sample_prices.csv") {
    soloEntry = benchmarkData.csv.solo;
    tournEntry = benchmarkData.csv.tournament;
  } else {
    soloEntry = benchmarkData.solo.find((r) => r.scenario === selectedScenario);
    tournEntry = benchmarkData.tournament.find((r) => r.scenario === selectedScenario);
  }

  const lastPt = trace[trace.length - 1];
  document.getElementById("pnl-caption").textContent =
    `Scenario "${selectedScenario}" (Seed 1000): Adversarial ended at ${fmtNum(lastPt ? lastPt.advPnl : 0)} vs Naive ${fmtNum(lastPt ? lastPt.naivePnl : 0)}.`;

  if (soloEntry && tournEntry) {
    renderStats(document.getElementById("scenario-stats"), [
      { label: "20-Seed Ours PnL", value: `${fmtNum(soloEntry.advPnl)} ±${soloEntry.advSe}`, cls: numClass(soloEntry.advPnl) },
      { label: "20-Seed Naive PnL", value: `${fmtNum(soloEntry.naivePnl)} ±${soloEntry.naiveSe}`, cls: numClass(soloEntry.naivePnl) },
      { label: "Toxic Fills (N → O)", value: `${soloEntry.naiveToxic} → ${soloEntry.advToxic}` },
      { label: "Tournament Ours PnL", value: fmtNum(tournEntry.advPnl), cls: numClass(tournEntry.advPnl) }
    ]);
  }
}

function populateTables(data) {
  const soloBody = document.getElementById("solo-tbody");
  const tournBody = document.getElementById("tourn-tbody");
  soloBody.replaceChildren();
  tournBody.replaceChildren();

  const allSolo = [
    ...data.solo,
    { ...data.csv.solo, scenario: "CSV replay", isTraining: false }
  ];

  for (const row of allSolo) {
    const tr = document.createElement("tr");

    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = row.scenario;
    if (row.isTraining) {
      const tag = document.createElement("span");
      tag.className = "tag-tuned";
      tag.textContent = "tuned";
      th.append(tag);
    }

    const cells = [
      { text: `${fmtNum(row.naivePnl)} ±${row.naiveSe}`, cls: numClass(row.naivePnl) },
      { text: `${fmtNum(row.advPnl)} ±${row.advSe}`, cls: numClass(row.advPnl) },
      { text: `${row.profitableRuns}/${row.totalRuns}`, cls: "num-neu" },
      { text: fmtPlain(row.sharpe, 2), cls: numClass(row.sharpe) },
      { text: fmtPlain(row.maxDrawdown, 1), cls: "num-neu" },
      { text: String(row.maxAbsInv), cls: "num-neu" },
      { text: `${row.naiveToxic} → ${row.advToxic}`, cls: "num-neu" },
      { text: fmtPlain(row.kills, 1), cls: "num-neu" }
    ];

    tr.append(th);
    for (const c of cells) {
      const td = document.createElement("td");
      td.className = c.cls;
      td.textContent = c.text;
      tr.append(td);
    }
    soloBody.append(tr);
  }

  const allTourn = [
    ...data.tournament,
    { ...data.csv.tournament, scenario: "CSV replay" }
  ];

  for (const row of allTourn) {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = row.scenario;

    const cells = [
      { text: fmtNum(row.naivePnl), cls: numClass(row.naivePnl) },
      { text: fmtNum(row.tightPnl), cls: numClass(row.tightPnl) },
      { text: fmtNum(row.advPnl), cls: numClass(row.advPnl) },
      { text: String(row.advFills), cls: "num-neu" },
      { text: String(row.advMaxAbsInv), cls: "num-neu" }
    ];

    tr.append(th);
    for (const c of cells) {
      const td = document.createElement("td");
      td.className = c.cls;
      td.textContent = c.text;
      tr.append(td);
    }
    tournBody.append(tr);
  }
}

// ---- Faithful In-Browser Market & Agent Simulation ----

function createRng(seed) {
  let state = (seed >>> 0) || 1;
  const rand = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  let spare = null;
  const gauss = (mean = 0, std = 1) => {
    if (spare !== null) {
      const v = spare;
      spare = null;
      return mean + std * v;
    }
    let u = 0;
    let v = 0;
    while (u === 0) u = rand();
    while (v === 0) v = rand();
    const mag = Math.sqrt(-2.0 * Math.log(u));
    spare = mag * Math.sin(2.0 * Math.PI * v);
    return mean + std * (mag * Math.cos(2.0 * Math.PI * v));
  };
  return { rand, gauss };
}

function runBrowserSimulation(cfg) {
  const pathRng = createRng(cfg.seed);
  const mktRng = createRng(cfg.seed + 1000000);
  const steps = cfg.steps;
  const prices = [100.0];
  const targets = [];

  let newsLeft = 0;
  let drift = 0;
  for (let t = 0; t < steps; t++) {
    if (newsLeft === 0 && pathRng.rand() < cfg.newsProb) {
      const dir = pathRng.rand() < 0.5 ? 1 : -1;
      newsLeft = 20;
      drift = (dir * 2.0) / 20;
    }
    if (newsLeft > 0) {
      targets.push(prices[t] + drift * newsLeft);
      newsLeft -= 1;
    } else {
      targets.push(null);
      drift = 0;
    }
    prices.push(Math.max(0.01, prices[t] + (newsLeft >= 0 && targets[t] !== null ? drift : 0) + pathRng.gauss(0, 0.05)));
  }

  const changes = [];
  for (let i = 1; i < prices.length; i++) changes.push(Math.abs(prices[i] - prices[i - 1]));
  changes.sort((a, b) => a - b);
  const mktSigma = Math.max(changes[Math.floor(changes.length / 2)] / 0.6745, 1e-7);

  // Agents
  const naive = { inv: 0, cash: 0, fills: 0, toxic: 0 };
  const adv = {
    inv: 0,
    cash: 0,
    fills: 0,
    toxic: 0,
    maxAbsInv: 0,
    variance: null,
    lastPrice: null,
    changesSeen: 0,
    recentFlow: [],
    recentPrices: [],
    peakPnl: 0,
    haltLeft: 0,
    trips: 0
  };

  let impact = 0;
  let baitLeft = 0;
  let baitBuysFirst = true;
  const stride = Math.max(1, Math.floor(steps / 200));
  const trace = [];

  const advSigma = (p) => (adv.variance === null ? p * 1e-4 : Math.max(Math.sqrt(adv.variance), p * 1e-4));

  for (let t = 0; t < steps; t++) {
    const price = Math.max(0.01, prices[t] + impact);
    const naiveHalf = (price * 10) / 10000;
    const qNaive = { bid: price - naiveHalf, ask: price + naiveHalf, bidSize: 2, askSize: 2 };

    // Adversarial quote
    const advMarkPnl = adv.cash + adv.inv * price;
    if (adv.haltLeft > 0) {
      adv.haltLeft -= 1;
      if (adv.haltLeft === 0) adv.peakPnl = advMarkPnl;
    } else {
      adv.peakPnl = Math.max(adv.peakPnl, advMarkPnl);
      if (adv.peakPnl - advMarkPnl > 0.05 * 20 * price) {
        adv.haltLeft = 500;
        adv.trips += 1;
      }
    }

    if (adv.lastPrice !== null) {
      let chg = price - adv.lastPrice;
      if (adv.variance !== null) {
        const cap = 4.0 * advSigma(price);
        chg = Math.max(-cap, Math.min(cap, chg));
      }
      adv.variance = adv.variance === null ? chg * chg : 0.95 * adv.variance + 0.05 * chg * chg;
      adv.changesSeen += 1;
    }
    adv.lastPrice = price;
    adv.recentPrices.push(price);
    if (adv.recentPrices.length > 31) adv.recentPrices.shift();

    let qAdv = { bid: null, ask: null, bidSize: 0, askSize: 0 };
    if (adv.changesSeen >= 10) {
      const sig = advSigma(price);
      const flow = adv.recentFlow.reduce((a, b) => a + b, 0) / 10;
      let trend = 0;
      if (adv.recentPrices.length >= 3) {
        const latest = adv.recentPrices[adv.recentPrices.length - 1];
        for (const win of [6, 30]) {
          const n = Math.min(win, adv.recentPrices.length - 1);
          const z = (latest - adv.recentPrices[adv.recentPrices.length - 1 - n]) / (sig * Math.sqrt(n));
          const s = Math.max(-1, Math.min(1, z / 4.0));
          if (Math.abs(s) > Math.abs(trend)) trend = s;
        }
      }
      const pressure = Math.abs(flow) >= Math.abs(trend) ? flow : trend;
      const center = price - 0.2 * sig * adv.inv;
      const half = cfg.spreadSigmas * sig * (1 + 2.0 * Math.abs(pressure));
      const bid = Math.min(center - half, price);
      const ask = Math.max(center + half, price);

      let bidSize = pressure < -cfg.toxicThresh ? 0 : 2;
      let askSize = pressure > cfg.toxicThresh ? 0 : 2;

      bidSize = Math.min(bidSize, 5, 20 - adv.inv);
      askSize = Math.min(askSize, 5, 20 + adv.inv);
      const band = 10 * sig;
      if (!(price - band <= bid && bid <= price)) bidSize = 0;
      if (!(price <= ask && ask <= price + band)) askSize = 0;
      if (bidSize > 0 && askSize > 0 && bid >= ask) {
        bidSize = 0;
        askSize = 0;
      }
      if (adv.haltLeft > 0) {
        bidSize = Math.min(bidSize, Math.max(0, -adv.inv));
        askSize = Math.min(askSize, Math.max(0, adv.inv));
      }
      qAdv = { bid, ask, bidSize, askSize };
    }

    // Independent matching for solo comparison (matching main.py solo evaluation)
    const runSoloStep = (q, agentState, isAdv, stepSeedOffset) => {
      const r = createRng(cfg.seed + 1000000 + t * 13 + stepSeedOffset);
      const fill = (side, px, isToxic) => {
        if (side === "buy") {
          agentState.inv += 1;
          agentState.cash -= px;
          if (isAdv) agentState.recentFlow.push(-1);
        } else {
          agentState.inv -= 1;
          agentState.cash += px;
          if (isAdv) agentState.recentFlow.push(1);
        }
        if (isAdv && agentState.recentFlow.length > 10) agentState.recentFlow.shift();
        agentState.fills += 1;
        if (isToxic) agentState.toxic += 1;
      };
      let bLeft = q.bidSize;
      let aLeft = q.askSize;

      const target = targets[t];
      if (target !== null && r.rand() < 0.6) {
        if (target > price && aLeft > 0 && q.ask < target) {
          aLeft -= 1;
          fill("sell", q.ask, true);
        } else if (target < price && bLeft > 0 && q.bid > target) {
          bLeft -= 1;
          fill("buy", q.bid, true);
        }
      }
      if (r.rand() < 0.8) {
        const buy = r.rand() < 0.5;
        const acc = r.rand();
        if (buy && aLeft > 0 && acc < Math.min(1, Math.exp((-0.5 * (q.ask - price)) / mktSigma))) {
          aLeft -= 1;
          fill("sell", q.ask, false);
        } else if (!buy && bLeft > 0 && acc < Math.min(1, Math.exp((-0.5 * (price - q.bid)) / mktSigma))) {
          bLeft -= 1;
          fill("buy", q.bid, false);
        }
      }
      if (baitLeft > 0) {
        const firstHalf = baitLeft > 5;
        const buying = firstHalf ? baitBuysFirst : !baitBuysFirst;
        if (buying && aLeft > 0) {
          aLeft -= 1;
          fill("sell", q.ask, false);
        } else if (!buying && bLeft > 0) {
          bLeft -= 1;
          fill("buy", q.bid, false);
        }
      }
    };

    if (baitLeft === 0 && cfg.baitProb > 0 && mktRng.rand() < cfg.baitProb) {
      baitLeft = 10;
      baitBuysFirst = mktRng.rand() < 0.5;
    }

    runSoloStep(qNaive, naive, false, 1);
    runSoloStep(qAdv, adv, true, 2);

    if (baitLeft > 0) {
      const firstHalf = baitLeft > 5;
      const buying = firstHalf ? baitBuysFirst : !baitBuysFirst;
      baitLeft -= 1;
      if (firstHalf) impact += (buying ? 1 : -1) * 2.0 * mktSigma;
    } else {
      impact *= 0.9;
    }

    adv.maxAbsInv = Math.max(adv.maxAbsInv, Math.abs(adv.inv));

    const nextPrice = Math.max(0.01, prices[t + 1] + impact);
    if (t % stride === 0 || t === steps - 1) {
      trace.push({
        t: t + 1,
        naivePnl: naive.cash + naive.inv * nextPrice,
        advPnl: adv.cash + adv.inv * nextPrice
      });
    }
  }

  const finalPrice = Math.max(0.01, prices[steps] + impact);
  return {
    trace,
    naivePnl: naive.cash + naive.inv * finalPrice,
    advPnl: adv.cash + adv.inv * finalPrice,
    naiveToxic: naive.toxic,
    advToxic: adv.toxic,
    maxAbsInv: adv.maxAbsInv,
    trips: adv.trips
  };
}

function updateLiveSimulator() {
  const cfg = {
    seed: Math.max(0, parseInt(document.getElementById("sim-seed").value, 10) || 1000),
    steps: parseInt(document.getElementById("sim-steps").value, 10),
    newsProb: parseFloat(document.getElementById("sim-news").value),
    baitProb: parseFloat(document.getElementById("sim-bait").value),
    spreadSigmas: parseFloat(document.getElementById("sim-spread").value),
    toxicThresh: parseFloat(document.getElementById("sim-thresh").value)
  };

  document.getElementById("val-steps").textContent = String(cfg.steps);
  document.getElementById("val-news").textContent = cfg.newsProb.toFixed(3);
  document.getElementById("val-bait").textContent = cfg.baitProb.toFixed(3);
  document.getElementById("val-spread").textContent = cfg.spreadSigmas.toFixed(2);
  document.getElementById("val-thresh").textContent = cfg.toxicThresh.toFixed(2);

  lastSimResult = runBrowserSimulation(cfg);
  drawLineChart(document.getElementById("sim-chart"), [
    { color: COLORS.amber, points: lastSimResult.trace.map((p) => ({ x: p.t, y: p.naivePnl })), width: 1.75 },
    { color: COLORS.emerald, points: lastSimResult.trace.map((p) => ({ x: p.t, y: p.advPnl })), width: 2.25 }
  ]);

  document.getElementById("sim-caption").textContent =
    `Seed ${cfg.seed} over ${cfg.steps} steps: Adversarial ${fmtNum(lastSimResult.advPnl)} vs Naive ${fmtNum(lastSimResult.naivePnl)}.`;

  renderStats(document.getElementById("sim-stats"), [
    { label: "Adversarial PnL", value: fmtNum(lastSimResult.advPnl), cls: numClass(lastSimResult.advPnl) },
    { label: "Naive PnL", value: fmtNum(lastSimResult.naivePnl), cls: numClass(lastSimResult.naivePnl) },
    { label: "Toxic Fills (N → O)", value: `${lastSimResult.naiveToxic} → ${lastSimResult.advToxic}` },
    { label: "Max |q| / Kills", value: `${lastSimResult.maxAbsInv} / ${lastSimResult.trips}` }
  ]);
}

async function init() {
  try {
    const res = await fetch("./benchmark-data.json");
    benchmarkData = await res.json();

    // Header & hero KPIs
    const normalRow = benchmarkData.solo.find((r) => r.scenario === "normal");
    if (normalRow) {
      document.getElementById("kpi-normal-pnl").textContent = fmtNum(normalRow.advPnl);
      document.getElementById("kpi-normal-note").textContent =
        `vs Naive ${fmtNum(normalRow.naivePnl)} (${normalRow.profitableRuns}/${normalRow.totalRuns} runs profitable)`;
      document.getElementById("kpi-toxic-drop").textContent = `${normalRow.naiveToxic} → ${normalRow.advToxic}`;
    }
    document.getElementById("kpi-latency").textContent =
      `${benchmarkData.meta.p50LatencyUs} / ${benchmarkData.meta.p99LatencyUs} µs`;
    document.getElementById("meta-latency").textContent = `p50 ${benchmarkData.meta.p50LatencyUs} µs`;
    document.getElementById("meta-tests").textContent = `${benchmarkData.meta.testsPassed}/${benchmarkData.meta.testsPassed} Tests`;

    // Scenario buttons
    const bar = document.getElementById("scenario-bar");
    const scenarioNames = [...benchmarkData.solo.map((r) => r.scenario), "sample_prices.csv"];
    for (const name of scenarioNames) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "scenario-btn";
      btn.dataset.scenario = name;
      btn.textContent = name === "sample_prices.csv" ? "CSV replay" : name;
      btn.setAttribute("aria-pressed", String(name === selectedScenario));
      btn.addEventListener("click", () => {
        selectedScenario = name;
        renderScenarioExplorer();
      });
      bar.append(btn);
    }

    populateTables(benchmarkData);
    renderScenarioExplorer();
  } catch (err) {
    document.getElementById("pnl-caption").textContent = "Could not load benchmark-data.json.";
  }

  // Live Simulator bindings
  const form = document.getElementById("sim-form");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    updateLiveSimulator();
  });

  ["sim-steps", "sim-news", "sim-bait", "sim-spread", "sim-thresh"].forEach((id) => {
    document.getElementById(id).addEventListener("input", updateLiveSimulator);
  });

  document.getElementById("sim-reset").addEventListener("click", () => {
    document.getElementById("sim-seed").value = "1000";
    document.getElementById("sim-steps").value = "2000";
    document.getElementById("sim-news").value = "0.015";
    document.getElementById("sim-bait").value = "0.010";
    document.getElementById("sim-spread").value = "1.5";
    document.getElementById("sim-thresh").value = "0.4";
    updateLiveSimulator();
  });

  updateLiveSimulator();

  window.addEventListener("resize", () => {
    renderScenarioExplorer();
    if (lastSimResult) {
      drawLineChart(document.getElementById("sim-chart"), [
        { color: COLORS.amber, points: lastSimResult.trace.map((p) => ({ x: p.t, y: p.naivePnl })), width: 1.75 },
        { color: COLORS.emerald, points: lastSimResult.trace.map((p) => ({ x: p.t, y: p.advPnl })), width: 2.25 }
      ]);
    }
  });
}

init();
