"""Run one strategy day by day, charge the same realised costs to all of them, and write what happened for the ledger.

A strategy only says which weights it wants. This file turns weights into whole lots, fills them at the 01:00 open, charges
fees, half-spread and impact, forces out coins that stopped trading, and records every price, trade and funding payment.
"""
from dataclasses import dataclass
from pathlib import Path
import subprocess

import numpy as np

import optimize
from forecast import covariance

ROOT = Path(__file__).parent
LOTS = 10 ** 6
UNITS = 10 ** 8
SMALLEST = 1e-4          # trades under 1 bp of equity are skipped
MAINTENANCE = 0.05       # assumed maintenance margin, share of the short's mark value


@dataclass(frozen=True)
class Costs:
    """Per leg, in basis points of the value traded. `impact` multiplies daily volatility times sqrt(size / day volume)."""
    spot_fee: float = 5.0
    perp_fee: float = 3.0
    spot_spread: float = 1.0
    perp_spread: float = 1.0
    impact: float = 0.5
    penalty: float = 50.0     # extra, on both legs, when a coin stops trading and must be closed

    @property
    def linear(self):
        return self.spot_fee + self.perp_fee + self.spot_spread + self.perp_spread


def expected_impact(panel, d, costs, equity):
    """Coefficient k in k|x|^1.5, bp of equity, from trailing volume. Realised impact uses the day's own volume instead."""
    volume = np.where(np.nan_to_num(panel.liquidity[d]) > 0, np.nan_to_num(panel.liquidity[d]), np.nan)
    if np.isnan(volume).any():         # a coin that lost eligibility: use yesterday's thinner market
        volume = np.where(np.isnan(volume), np.maximum(np.minimum(panel.volume_spot[d - 1], panel.volume_perp[d - 1]), 1e4), volume)
    return 2 * costs.impact * np.nan_to_num(panel.spot_vol[d], nan=0.05) * 1e4 * np.sqrt(equity / volume)


@dataclass
class Result:
    events: list
    first: int
    days: int
    equity: np.ndarray
    weights: np.ndarray        # holding after trading [day, coin]
    lots: np.ndarray           # the same in contract lots, one row per day
    trades: np.ndarray         # lots traded at each open, including the closing sale [day + 1, coin]
    forced: list
    solver_failures: int = 0


def run(panel, strategy, begin, end, costs=Costs(), capital=1_000_000):
    """Trade on rows begin to end-1 and close everything on row `end`."""
    n = len(panel.symbols)
    lots, cash, missed, forced = np.zeros(n, np.int64), float(capital), np.zeros(n, int), []
    events, path, weights, held, trades = [f"C {capital * UNITS}"], [], [], [], []
    settlements = [dict() for _ in range((end - begin) * 24 + 1)]
    for i, table in enumerate(panel.events):
        inside = (table[:, 0] > begin * 24 + 1) & (table[:, 0] <= end * 24 + 1)
        for hour, rate, mark in table[inside]:
            settlements[hour - begin * 24 - 1][i] = (int(rate), int(mark))
    fixed = [int(round(x * 1e4)) for x in (costs.spot_fee, costs.perp_fee, costs.spot_spread, costs.perp_spread)]
    strategy.reset()
    for d in range(begin, end + 1):
        hour = (panel.first + d) * 24 + 1
        spot, perp = panel.spot[d], panel.perp[d]
        # Bring yesterday's holding to today's opening prices.
        active = np.flatnonzero(lots)
        events += [f"V {hour} {i} {int(spot[i])} {int(perp[i])}" for i in active]
        if d > begin:
            cash += float(np.sum(lots[active] / LOTS * (last_perp[active] - perp[active]))) / UNITS
            events.append(f"E {hour}")
            path.append(cash + float(np.sum(lots[active] / LOTS * spot[active])) / UNITS)
        # Decide with prices seen at 00:00.
        seen = np.where(np.isfinite(panel.seen_spot[d]), panel.seen_spot[d], 0.0)
        equity = cash + float(np.sum(lots / LOTS * seen)) / UNITS
        now = lots / LOTS * seen / UNITS / equity
        if d == end:
            want = np.zeros(n)
        else:
            want = np.asarray(strategy.target(d, now, equity), float)
        missed = np.where((lots > 0) & ~panel.open[d], missed + 1, 0)
        gone = missed >= 2
        with np.errstate(divide="ignore", invalid="ignore"):
            wanted = np.where(want > 0, np.rint(want * equity / (seen / UNITS) * LOTS), 0)
        change = np.where(np.abs(want - now) < SMALLEST, 0, np.nan_to_num(wanted).astype(np.int64) - lots)
        change = np.where((want <= 0) & (lots > 0), -lots, change)
        change = np.where(panel.open[d], change, 0)
        if d == end:
            change = -lots
        change = np.where(gone, -lots, change)
        for i in np.flatnonzero(change):
            q = int(change[i])
            value = np.array([abs(q) / LOTS * spot[i], abs(q) / LOTS * perp[i]]) / UNITS
            # A forced exit happens after trading stopped, so its impact uses the last day on which both markets were open.
            on = d - missed[i] if gone[i] else d
            volume = np.maximum([panel.volume_spot[on, i], panel.volume_perp[on, i]], 1e4)
            sigma = np.nan_to_num(panel.spot_vol[d, i], nan=0.05)
            impact = [int(round(x)) for x in costs.impact * sigma * np.sqrt(value / volume) * UNITS]
            penalty = int(round(costs.penalty * 1e4)) if gone[i] or (d == end and not panel.open[d, i]) else 0
            if penalty:
                forced.append((int(panel.first + d), panel.symbols[i]))
            rates = [*fixed, *impact, penalty]
            events.append(f"T {hour} {i} {q} {int(spot[i])} {int(perp[i])} " + " ".join(map(str, rates)))
            charge = value[0] * (rates[0] + rates[2] + rates[4] + penalty) + value[1] * (rates[1] + rates[3] + rates[5] + penalty)
            cash -= np.sign(q) * value[0] + charge / UNITS
        lots = lots + change
        trades.append(change)
        last_perp = perp
        if d == end:
            events.append(f"E {hour}")
            path[-1] = cash
            break
        events.append(f"R {hour}")
        value = lots / LOTS * spot / UNITS
        weights.append(np.nan_to_num(value) / (cash + np.nansum(value)))
        held.append(lots.copy())
        active = np.flatnonzero(lots)
        if len(active):
            for h in range(24):
                top = panel.high[d * 24 + 1 + h, active]
                events += [f"M {hour + h} {i} {int(m)}" for i, m in zip(active, top) if np.isfinite(m)]
                events.append(f"H {hour + h}")
                for i, (rate, mark) in settlements[(d - begin) * 24 + 1 + h].items():
                    if lots[i]:
                        events.append(f"F {hour + h + 1} {i} {rate} {mark}")
                        cash += lots[i] / LOTS * rate * mark / UNITS / UNITS
    return Result(events, int(panel.first + begin), end - begin, np.array(path), np.array(weights), np.array(held), np.array(trades), forced,
                  getattr(strategy, "failures", 0))


COLUMNS = ("time", "equity", "spot", "perp", "funding", "fee", "spread", "impact", "penalty", "traded", "held", "shortfalls", "top_up")


def executable():
    for name in ("build/ledger.exe", "build/ledger"):
        if (ROOT / name).exists():
            return ROOT / name
    raise FileNotFoundError("Build the ledger first: cmake -S . -B build && cmake --build build")


def ledger_lines(events, folder, name="events", maintenance=MAINTENANCE):
    """Run the C++ book on the events and return its printed lines."""
    path = Path(folder) / f"{name}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(events) + "\n", encoding="ascii")
    done = subprocess.run([str(executable()), str(path), str(round(maintenance * UNITS))], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout.splitlines()


def account(result, folder, name="events", maintenance=MAINTENANCE):
    """Daily table in dollars from the C++ book. The last two E records are one day (hold, then sell everything)."""
    rows = [[int(x) for x in line.split()[1:]] for line in ledger_lines(result.events, folder, name, maintenance)]
    if len(rows) == result.days + 1:
        final = rows.pop()
        rows[-1] = [final[0], final[1], *(a + b for a, b in zip(rows[-1][2:10], final[2:10])), rows[-1][10], *rows[-1][11:]]
    table = {c: np.array([r[k] / (1 if c in ("time", "shortfalls") else 1e22) for r in rows]) for k, c in enumerate(COLUMNS)}
    if not np.allclose(table["equity"], result.equity, rtol=1e-8, atol=1e-4):
        raise RuntimeError("The simulator and the ledger disagree about equity")
    return table


# ---------------------------------------------------------------- strategies

class Cash:
    def __init__(self, panel):
        self.zero = np.zeros(len(panel.symbols))

    def reset(self):
        pass

    def target(self, d, now, equity):
        return self.zero


class Top:
    """Equal dollars in the `count` eligible coins with the highest funding over the last day. None means all of them."""

    def __init__(self, panel, count, gross):
        self.panel, self.count, self.gross = panel, count, gross

    def reset(self):
        pass

    def target(self, d, now, equity):
        names = np.flatnonzero(self.panel.member[d])
        if self.count:
            names = names[np.argsort(-self.panel.funding[d, names], kind="stable")][:self.count]
        want = np.zeros(len(now))
        if len(names):
            want[names] = self.gross / len(names)
        return want


class Switch:
    """Five equal slots. Keep a coin unless moving is expected to gain more than both legs' costs plus a buffer.

    `expected` holds the income expected from each coin over the assumed holding period, in bp [day, coin]. The plain rule uses
    lagged average funding times the holding period.
    """

    def __init__(self, panel, expected, buffer, linear, slots=5, slot=0.15, gross_cap=0.75):
        self.gross_cap = gross_cap
        self.panel, self.expected, self.buffer, self.linear = panel, np.nan_to_num(expected), buffer, linear
        self.slots, self.slot, self.log = slots, slot, []

    def reset(self):
        self.log = []

    def target(self, d, now, equity):
        gain = self.expected[d]
        want = np.where(now > 0, now, 0.0)
        want = np.where((want > 0) & ((want > self.slot * 4 / 3) | (want < self.slot * 2 / 3)), self.slot, want)
        if want.sum() > self.gross_cap + 0.05:                # keep the collateral reserve after a rally
            want *= self.gross_cap / want.sum()
        one, switch = self.linear, 2 * self.linear          # in or out trades one pair, a switch trades two
        for i in np.flatnonzero(want):                       # leave for cash
            if -gain[i] > one + self.buffer:
                want[i] = 0.0
        ready = [i for i in np.argsort(-gain, kind="stable") if self.panel.member[d, i] and want[i] == 0]
        for new in ready:
            if np.count_nonzero(want) < self.slots:
                if gain[new] > switch + self.buffer:         # in now and out later
                    want[new] = self.slot
                continue
            worst = min(np.flatnonzero(want), key=lambda i: gain[i])
            better = gain[new] - gain[worst]
            taken = better > switch + self.buffer
            self.log.append((d, int(worst), int(new), float(gain[worst]), float(gain[new]), switch, self.buffer, bool(taken)))
            if not taken:
                break
            want[worst], want[new] = 0.0, self.slot
        return want


class Optimizer:
    """Receding horizon: plan several steps, trade the first, look again tomorrow. One step gives the single-period version."""

    def __init__(self, panel, forecast, lengths, risk, costs, aware=True, method="shrinkage", coin_cap=0.15, gross_cap=0.75,
                 turnover_cap=0.5, tail_limit=None):
        self.panel, self.forecast, self.lengths, self.risk, self.costs, self.aware = panel, forecast, lengths, risk, costs, aware
        self.method, self.coin_cap, self.gross_cap, self.turnover_cap, self.tail_limit = method, coin_cap, gross_cap, turnover_cap, tail_limit
        self.failures = 0

    def reset(self):
        self.failures = 0

    def problem(self, d, now, equity):
        """Everything the solver needs on day d, for the coins that are eligible or held."""
        p = self.panel
        names = np.flatnonzero((p.member[d] | (now > 0)) & np.isfinite(self.forecast[d]).all(1))
        cap = np.where(p.member[d, names], np.maximum(self.coin_cap, 0), np.minimum(now[names], self.coin_cap))
        linear = np.full(len(names), self.costs.linear if self.aware else 0.0)
        impact = expected_impact(p, d, self.costs, equity)[names] if self.aware else np.zeros(len(names))
        spread = covariance(p, d, names, self.method)
        more = {}
        if self.tail_limit is not None:
            r = np.nan_to_num(p.hedged[max(d - 91, 0):d - 1, names]) * 1e4
            more = dict(scenarios=r, tail_limit=self.tail_limit)
        return names, dict(now=now[names], forecast=self.forecast[d, names].T, lengths=self.lengths, covariance=spread, risk=self.risk,
                           linear=linear, impact=impact, coin_cap=cap, gross_cap=self.gross_cap, turnover_cap=self.turnover_cap, **more)

    def target(self, d, now, equity):
        names, problem = self.problem(d, now, equity)
        want = np.zeros(len(now))
        if not len(names):
            return want
        try:
            first = optimize.solve(**problem)[0]
        except ArithmeticError:
            self.failures += 1
            return now
        want[names] = np.where(first < SMALLEST, 0.0, first)
        return want
