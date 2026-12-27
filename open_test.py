"""Open the test period once, with every setting read from protocol.json, and save reports/test.json.

  python open_test.py                 the first run, at the commit that fixed the protocol
  python open_test.py delisting-fix   the same after one bug fix, saved in reports/test-delisting-fix.json

It stops if the protocol has uncommitted changes or if that report already exists.
"""
import json
from pathlib import Path
import pickle
import subprocess
import sys

import panel as panels
from reference import as_text, replay
from simulate import MAINTENANCE, UNITS, ledger_lines
from study import CAPITAL, COSTS, DATA, evaluate, run_all

HERE = Path(__file__).parent


def committed():
    """The commit that last changed the protocol. Refuses to go on if the file differs from it."""
    git = lambda *a: subprocess.run(["git", "-C", str(HERE), *a], capture_output=True, text=True, check=True).stdout.strip()
    if git("status", "--porcelain", "protocol.json", "study.py", "simulate.py", "optimize.py", "forecast.py", "panel.py", "stats.py"):
        raise SystemExit("Commit the protocol and code first")
    return git("log", "-1", "--format=%H %cI", "--", "protocol.json")


def rejected_switch(panel, log, choice, begin, end):
    """Follow the first refused switch in the period whose full holding period can be observed."""
    hold = choice["switch"]["hold"]
    for d, held, other, gain_held, gain_other, cost, buffer, taken in log:
        if not taken and gain_other > gain_held and d + hold < end:
            break
    else:
        return None
    days = []
    for k in range(d, d + hold):
        row = dict(day=panels.label(panel.first + k))
        for name, i in (("kept", held), ("refused", other)):
            row[name] = float(panel.hedged[k, i] * 1e4)
        days.append(row)
    kept, refused = (sum(r[n] for r in days) for n in ("kept", "refused"))
    return dict(day=panels.label(panel.first + d), kept=panel.symbols[held], refused=panel.symbols[other], holding_days=hold,
                expected_kept_bp=gain_held, expected_refused_bp=gain_other, expected_gain_bp=gain_other - gain_held,
                cost_of_four_trades_bp=cost, buffer_bp=buffer, realised_kept_bp=kept, realised_refused_bp=refused,
                realised_gain_after_cost_bp=refused - kept - cost, days=days)


def main(fix=""):
    protocol = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
    commit = committed()
    target = HERE / (f"reports/test-{fix}.json" if fix else "reports/test.json")
    if target.exists():
        raise SystemExit("The test period was already opened")
    p = panels.build(start="2022-01-01", stop="2026-12-01")
    path = DATA / "full.pickle"
    path.write_bytes(pickle.dumps(p, protocol=5))
    begin, end = panels.day(protocol["test"]["first_day"]) - p.first, panels.day(protocol["test"]["closing_day"]) - p.first
    notes, coins = p.notes, int(p.member[begin:end].any(0).sum())
    del p
    report, ran = evaluate(path, protocol["choice"], begin, end, protocol["statistics"]["block_days"])
    events = ran[("base", "multi-period")][2]["events"]
    lines = ledger_lines(events, DATA / "events", "check")
    if lines != as_text(replay(events, round(MAINTENANCE * UNITS))):
        raise SystemExit("The two ledgers disagree")
    more = {}
    if fix:
        first, last = (panels.day(protocol["development"][k]) - panels.day("2022-01-01") for k in ("first_day", "last_day"))
        again = run_all([((n,), n, protocol["choice"], COSTS["base"], CAPITAL, first, last + 1, False) for n in report["main"]], path)
        more = dict(development_again={n: v[1] for (n,), v in again.items()})
    p = pickle.loads(path.read_bytes())
    trace = rejected_switch(p, ran[("base", "switch")][2]["log"], protocol["choice"], begin, end)
    report = dict(period="test", protocol_commit=commit, data_notes=notes, coins=coins,
                  ledger_check=dict(records=len(events), days=len(lines), identical=True), rejected_switch=trace, **report, **more)
    target.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
