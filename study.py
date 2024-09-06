"""Everything both periods share: how strategies are built from the protocol, and every table that is reported."""
from multiprocessing import Pool
import pickle
from pathlib import Path

import numpy as np

import panel as panels
from forecast import BP, covariance, lagged_funding, ridge
from simulate import LOTS, MAINTENANCE, UNITS, Cash, Costs, Optimizer, Switch, Top, account, run
from stats import compare, daily_return, holm, summary

DATA = Path(__file__).parent / "data"
CAPITAL = 1_000_000
COSTS = {
    "base": Costs(),
    "earlier 1 bp": Costs(spot_fee=1, perp_fee=1, spot_spread=0, perp_spread=0, impact=0),
    "ordinary retail fees": Costs(spot_fee=10, perp_fee=5),
    "no impact": Costs(impact=0),
    "double impact": Costs(impact=1.0),
}
SHARED = {}


def lengths(buckets):
    return [b - a for a, b in buckets]


class Forecasts:
    """Forecast tables made once per process and reused."""

    def __init__(self, panel):
        self.panel, self.made = panel, {}

    def get(self, kind, buckets):
        key = kind, tuple(map(tuple, buckets))
        if key not in self.made:
            name, value = kind
            if name == "blend":              # half ridge, half the 30-day average of funding
                self.made[key] = (self.get(("ridge", value), buckets) + self.get(("lagged", 30), buckets)) / 2
            elif name == "ridge":
                self.made[key] = ridge(self.panel, buckets, value)
            else:
                self.made[key] = np.repeat(lagged_funding(self.panel, int(value))[:, :, None], len(buckets), axis=2)
        return self.made[key]


def build(name, panel, forecasts, choice, costs):
    """A strategy by name. `choice` holds the settings picked on the development period."""
    if name == "cash":
        return Cash(panel)
    if name == "equal weight":
        return Top(panel, None, choice["gross_cap"])
    if name == "top two":
        return Top(panel, 2, choice["gross_cap"])
    if name == "switch":
        c = choice["switch"]
        return Switch(panel, lagged_funding(panel, c["days"]) * c["hold"], c["buffer"], costs.linear)
    if name == "forecast switch":        # the same rule reading the optimizer's kind of forecast instead of lagged funding
        c = choice["forecast_switch"]
        expected = forecasts.get(tuple(c["forecast"]), c["buckets"]) @ np.array(lengths(c["buckets"]), float)
        return Switch(panel, expected, c["buffer"], costs.linear)
    c = choice[{"single-period": "single", "multi-period, changing forecast": "changing"}.get(name, "multi")]
    limits = dict(method=choice["covariance"], coin_cap=choice["coin_cap"], gross_cap=choice["gross_cap"], turnover_cap=choice["turnover_cap"])
    kind = tuple(c["forecast"])
    if name == "single-period":
        return Optimizer(panel, forecasts.get(kind, [(0, 1)]), [c["hold"]], c["risk"], costs, **limits)
    plan = forecasts.get(kind, c["buckets"])
    return Optimizer(panel, plan, lengths(c["buckets"]), c["risk"], costs, aware=name != "cost-blind",
                     tail_limit=c.get("tail_limit"), **limits)


def start_worker(path):
    SHARED["panel"] = pickle.loads(Path(path).read_bytes())
    SHARED["forecasts"] = Forecasts(SHARED["panel"])


def job(task):
    """Run one strategy and return its key, daily table, summary and extras."""
    key, name, choice, costs, capital, begin, end, extras = task
    panel = SHARED["panel"]
    strategy = build(name, panel, SHARED["forecasts"], choice, costs)
    result = run(panel, strategy, begin, end, costs, capital)
    folder = DATA / "events"
    tag = "-".join(str(k) for k in key).replace(" ", "_")
    table = account(result, folder, tag)
    more = dict(forced=[(panels.label(d), s) for d, s in result.forced], solver_failures=getattr(strategy, "failures", 0))
    if extras:
        more["risk"] = risk(panel, result, table, capital, begin, folder, tag)
        more["average_weight"] = {panel.symbols[i]: float(w) for i, w in enumerate(np.nan_to_num(result.weights).mean(0)) if w > 1e-4}
        more["weights"], more["log"] = result.weights, getattr(strategy, "log", [])
    if name == "multi-period" and extras:
        more["events"] = result.events
    (folder / f"{tag}.txt").unlink()
    return key, table, summary(table, capital), more


def run_all(tasks, panel_path, processes=2):
    with Pool(processes, start_worker, (str(panel_path),)) as pool:
        out = {}
        for key, table, numbers, more in pool.imap_unordered(job, tasks):
            out[key] = table, numbers, more
            print(f"{' / '.join(map(str, key)):60} net {numbers['net_bp_per_day']:7.3f} bp  turnover {numbers['turnover_per_day']:.3f}"
                  f"  exposure {numbers['exposure']:.2f}", flush=True)
    return out


def wallet_stress(panel, result, table, begin, days, maintenance):
    """Hold each day's portfolio for `days` days with no transfer into the futures wallet. Hourly highs, all coins together."""
    opening = table["equity"] - (table["spot"] + table["perp"] + table["funding"])       # after the day's trades
    short, size = 0, []
    starts = [k for k in range(result.days - days + 1) if result.lots[k].any()]
    for k in starts:
        held = np.flatnonzero(result.lots[k])
        q = result.lots[k, held] / LOTS
        d = begin + k
        wallet = opening[k] - (q * panel.spot[d, held]).sum() / UNITS
        top = panel.high[d * 24 + 1:(d + days) * 24 + 1][:, held]
        top = np.where(np.isfinite(top), top, panel.perp[d, held])
        gap = (maintenance * (q * top).sum(1) + (q * (top - panel.perp[d, held])).sum(1)) / UNITS - wallet
        short += gap.max() > 0
        size.append(max(gap.max(), 0) / opening[k])
    return dict(starts=len(starts), share_short=float(short / len(starts)) if starts else 0.0,
                largest_need_share_of_equity=float(max(size, default=0)))


def risk(panel, result, table, capital, begin, folder, tag):
    out = {}
    for name, rate in (("margin 5%", MAINTENANCE), ("margin 10%", 0.10), ("margin 20%", 0.20)):
        t = account(result, folder, tag, rate) if rate != MAINTENANCE else table
        out[name] = dict(days_short=int((t["shortfalls"] > 0).sum()), top_ups=int(t["shortfalls"].sum()), dollars=float(t["top_up"].sum()))
    for days in (1, 3, 7):
        out[f"no transfers for {days} days"] = wallet_stress(panel, result, table, begin, days, MAINTENANCE)
    rows = slice(begin, begin + len(result.trades))
    late = np.nansum(result.trades / LOTS * (panel.perp_late[rows] - panel.perp[rows]), axis=1)[:-1] / UNITS
    opening = np.concatenate([[capital], table["equity"][:-1]])
    late = late / opening * BP                     # selling the perpetual an hour later gains if it rose
    out["hedge one hour late"] = dict(mean_bp_per_day=float(late.mean()), sd_bp=float(late.std()), worst_day_bp=float(late.min()))
    return out


def evaluate(panel_path, choice, begin, end, block):
    """The whole results table for one period."""
    names = ("cash", "equal weight", "top two", "switch", "forecast switch", "single-period", "multi-period",
             "multi-period, changing forecast", "cost-blind")
    tasks = [(("base", n), n, choice, COSTS["base"], CAPITAL, begin, end, True) for n in names]
    varied = [n for n in names[1:] if n != "multi-period, changing forecast"]
    for label, costs in COSTS.items():
        if label != "base":
            tasks += [((label, n), n, choice, costs, CAPITAL, begin, end, False) for n in varied]
    for size in (10, 50, 100):
        tasks += [((f"${size}M", n), n, choice, COSTS["base"], size * 1_000_000, begin, end, False) for n in varied]
    ran = run_all(tasks, panel_path)
    net = lambda key: daily_return(ran[key][0], int(key[0][1:-1]) * 1_000_000 if key[0].startswith("$") else CAPITAL)
    main = net(("base", "multi-period"))
    tests = {f"multi-period minus {other}": compare(main, net(("base", other)), block) for other in ("cost-blind", "switch", "cash")}
    for t, p in zip(tests.values(), holm([t["p"] for t in tests.values()])):
        t["p_holm"] = p
    report = dict(first_day=panels.label(ran[("base", "cash")][0]["time"][0] // 24 - 1), days=end - begin,
                  main={n: ran[("base", n)][1] | {k: v for k, v in ran[("base", n)][2].items() if k in ("forced", "solver_failures", "risk", "average_weight")}
                        for n in names},
                  comparisons=tests,
                  other_comparisons={f"multi-period minus {o}": compare(main, net(("base", o)), block) for o in ("forecast switch", "single-period", "multi-period, changing forecast", "top two", "equal weight")},
                  block_sensitivity={str(b): {o: compare(main, net(("base", o)), b) for o in ("cost-blind", "switch", "cash")} for b in (5, 20)},
                  costs={}, capacity={}, daily={n: [round(float(x), 5) for x in net(("base", n))] for n in names})
    brief = lambda s: {k: s[k] for k in ("net_bp_per_day", "turnover_per_day", "exposure", "worst_5pct_mean_bp")}
    for label in COSTS:
        report["costs"][label] = {n: brief(ran[(label, n)][1]) for n in varied} | {
            "multi-period minus " + o: compare(net((label, "multi-period")), net((label, o)) if o != "cash" else np.zeros(end - begin), block)
            for o in ("cost-blind", "switch", "cash")}
    for size in ("base", "$10M", "$50M", "$100M"):
        report["capacity"]["$1M" if size == "base" else size] = {n: brief(ran[(size, n)][1]) for n in varied}
    return report, ran


def forecast_scores(panel, forecasts, kinds, buckets, begin, end):
    """Squared-error skill against zero and mean daily rank correlation, for the mean hedged return over each bucket."""
    from scipy.stats import rankdata
    y, out = np.clip(panel.hedged * BP, -200, 200), {}
    for kind in kinds:
        table, row = forecasts.get(kind, buckets), {}
        for b, (start, stop) in enumerate(buckets):
            error = base = 0.0
            ranks = []
            for d in range(begin, end - stop + 1):
                f, t = table[d, :, b], y[d + start:d + stop].mean(0)
                use = panel.member[d] & np.isfinite(f) & np.isfinite(t)
                if use.sum() < 5:
                    continue
                error += ((t[use] - f[use]) ** 2).sum()
                base += (t[use] ** 2).sum()
                if f[use].std() > 0:
                    ranks.append(np.corrcoef(rankdata(f[use]), rankdata(t[use]))[0, 1])
            row[f"days {start} to {stop}"] = dict(skill=1 - error / base, rank_correlation=float(np.mean(ranks)))
        out[f"{kind[0]} {kind[1]}"] = row
    return out


def covariance_scores(panel, begin, end):
    """Realised volatility of the long-only least-risk mix under each estimate, and how honest its predicted risk was."""
    import optimize
    out = {}
    for method in ("shrinkage", "ewma"):
        got, said = [], []
        for d in range(begin, end - 1):
            names = np.flatnonzero(panel.member[d] & np.isfinite(panel.hedged[d]))
            s, n = covariance(panel, d, names, method), len(names)
            # Fully invested: a large equal reward for every coin makes the total weight reach one.
            h = optimize.solve(np.zeros(n), np.full((1, n), 1e4), [1], s, 1.0, np.zeros(n), np.zeros(n), np.full(n, 0.3), 1.0, 1.0)[0]
            got.append(float(h @ panel.hedged[d, names] * BP))
            said.append(float(h @ s @ h))
        got, said = np.array(got), np.array(said)
        out[method] = dict(realised_sd_bp=float(got.std()), mean_squared_over_predicted=float(np.mean(got ** 2 / said)),
                           likelihood_loss=float(np.mean(np.log(said) + got ** 2 / said)))
    return out
