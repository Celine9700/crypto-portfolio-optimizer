"""Choose every setting on 2022-07-01 to 2026-03-30 and save what was tried.

  python develop.py     needs the files from fetch.py. The table builder stops reading at 2026-04-01.

Rule for every choice: highest mean daily net return after base costs. Each tuned strategy gets a grid of similar size.
"""
from itertools import product
import json
from pathlib import Path
import pickle

import numpy as np

import panel as panels
from study import CAPITAL, COSTS, DATA, Forecasts, covariance_scores, evaluate, forecast_scores, run_all

HERE = Path(__file__).parent
PLANS = {7: [(0, 1), (1, 2), (2, 4), (4, 7)], 14: [(0, 1), (1, 2), (2, 4), (4, 7), (7, 14)],
         30: [(0, 1), (1, 2), (2, 4), (4, 7), (7, 14), (14, 30)]}
FIXED = dict(coin_cap=0.15, gross_cap=0.75, turnover_cap=0.5)


def main():
    p = panels.build(stop="2026-04-01")
    path = DATA / "development.pickle"
    path.write_bytes(pickle.dumps(p, protocol=5))
    begin, end = panels.day("2022-07-01") - p.first, len(p.spot) - 1
    print(len(p.symbols), "coins", p.notes, flush=True)
    forecasts = Forecasts(p)
    kinds = [("lagged", n) for n in (1, 3, 7, 14, 30)] + [("ridge", s) for s in (0.01, 0.1, 1.0)]
    scores = forecast_scores(p, forecasts, kinds, PLANS[30], begin, end)
    blend = [("blend", s) for s in (0.01, 0.1, 1.0)]
    scores |= forecast_scores(p, forecasts, blend, PLANS[30], begin, end)
    skill = lambda k: np.mean([v["skill"] for v in scores[f"{k[0]} {k[1]}"].values()])
    best_ridge = max(kinds[5:], key=skill)
    best_lag = max(kinds[:5], key=skill)
    mixed = "blend", best_ridge[1]
    spread = covariance_scores(p, begin, end)
    method = min(spread, key=lambda m: spread[m]["realised_sd_bp"])
    print(json.dumps(scores, indent=1), spread, best_ridge, best_lag, method, flush=True)
    symbols, notes = p.symbols, p.notes
    del p, forecasts                    # the workers load their own copy

    base = FIXED | dict(covariance=method)
    grid = {}
    for days, hold, buffer in product((7, 14, 30), (7, 14, 30), (0, 10)):
        grid[("switch", days, hold, buffer)] = "switch", base | dict(switch=dict(days=days, hold=hold, buffer=buffer))
    for kind, hold, buffer in product((best_ridge, mixed), (7, 14, 30), (0, 10)):
        grid[("forecast_switch", *kind, hold, buffer)] = "forecast switch", base | dict(
            forecast_switch=dict(forecast=kind, buckets=PLANS[hold], buffer=buffer))
    for kind, hold, r in product((best_ridge, best_lag, mixed), (7, 14, 30), (0.005, 0.05)):
        grid[("single", *kind, hold, r)] = "single-period", base | dict(single=dict(forecast=kind, hold=hold, risk=r))
        grid[("multi", *kind, hold, r)] = "multi-period", base | dict(multi=dict(forecast=kind, buckets=PLANS[hold], risk=r))
    kept = DATA / "grid.pickle"           # finished grid results, so that an interrupted search can go on
    ran = pickle.loads(kept.read_bytes()) if kept.exists() else {}
    todo = [(k, name, choice, COSTS["base"], CAPITAL, begin, end, False) for k, (name, choice) in grid.items() if k not in ran]
    for at in range(0, len(todo), 8):
        ran |= run_all(todo[at:at + 8], path)
        kept.write_bytes(pickle.dumps(ran))
    choice = dict(base)
    for family in ("switch", "forecast_switch", "single", "multi"):
        best = max((k for k in ran if k[0] == family), key=lambda k: ran[k][1]["net_bp_per_day"])
        choice[family] = grid[best][1][family]
    # Lagged funding gives every future day the same forecast. Also keep the best plan whose forecasts change over its horizon.
    best = max((k for k in ran if k[0] == "multi" and k[1] != "lagged"), key=lambda k: ran[k][1]["net_bp_per_day"])
    choice["changing"] = grid[best][1]["multi"]
    print(json.dumps(choice), flush=True)
    limits = {f"tail limit {t}": choice | dict(multi=choice["multi"] | dict(tail_limit=t)) for t in (3.0, 6.0)}
    tail = run_all([((k,), "multi-period", c, COSTS["base"], CAPITAL, begin, end, False) for k, c in limits.items()], path)
    report, _ = evaluate(path, choice, begin, end, block=10)
    pick = lambda s: {k: s[k] for k in ("net_bp_per_day", "daily_sd_bp", "turnover_per_day", "exposure", "worst_5pct_mean_bp", "max_drawdown")}
    report = dict(period="development", choice=choice, coins=len(symbols), data_notes=notes, forecast_scores=scores,
                  covariance_scores=spread, grid={" ".join(map(str, k)): pick(ran[k][1]) for k in sorted(ran, key=str)},
                  tail_limited={k[0]: pick(v[1]) for k, v in tail.items()}, **report)
    (HERE / "reports").mkdir(exist_ok=True)
    (HERE / "reports/development.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
