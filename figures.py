"""Draw figures/turnover.png from the saved reports: how much each strategy traded against what it kept.

  python figures.py
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
STYLE = {"cash": ("#7f7f7f", "s", "Cash"), "equal weight": ("#56B4E9", "^", "Equal weight"), "switch": ("#009E73", "D", "Simple switching rule"),
         "forecast switch": ("#000000", "*", "Switching rule, ridge blend"), "single-period": ("#CC79A7", "P", "One-step optimizer"),
         "multi-period": ("#0072B2", "o", "Multi-step optimizer"), "multi-period, changing forecast": ("#E69F00", "h", "Multi-step, ridge blend"),
         "cost-blind": ("#D55E00", "X", "Multi-step, costs ignored")}


def main():
    reports = [(t, json.loads((HERE / f"reports/{n}.json").read_text(encoding="utf-8"))) for n, t in
               (("development", "Development, July 2022 to March 2026"), ("test-delisting-fix", "Test, April to November 2026"))]
    figure, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True)
    for axis, (title, report) in zip(axes, reports):
        axis.axhline(0, color="#999999", linewidth=0.8)
        for name, (colour, marker, label) in STYLE.items():
            row = report["main"][name]
            axis.scatter(row["turnover_per_day"], row["net_bp_per_day"], color=colour, marker=marker, s=75, zorder=3, label=label, alpha=0.85)
        off = report["main"]["top two"]
        axis.text(0.98, 0.03, f"Not shown: top two by funding, {off['turnover_per_day']:.1f} traded, {off['net_bp_per_day']:.0f} bp".replace("-", "\u2212"),
                  transform=axis.transAxes, ha="right", fontsize=9, color="#555555")
        axis.set_xlim(-0.01, 0.27)
        axis.set_ylim(-3.2, 2.2)
        axis.set_title(title, fontsize=11)
        axis.set_xlabel("Value traded per day, both legs, as a multiple of equity")
        axis.spines[["top", "right"]].set_visible(False)
        axis.grid(color="#eeeeee")
        axis.set_axisbelow(True)
    axes[0].set_ylabel("Net return, basis points of equity per day")
    figure.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=4, frameon=False, fontsize=9)
    figure.tight_layout(rect=(0, 0.12, 1, 1))
    (HERE / "figures").mkdir(exist_ok=True)
    figure.savefig(HERE / "figures/turnover.png", dpi=160)


if __name__ == "__main__":
    main()
