"""Charts for the report, drawn only from results/. Colours follow the design, never its rank."""
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402

from . import analyse  # noqa: E402
from . import economics as eco  # noqa: E402
from .config import FIGURES, PARAMS, RESULTS  # noqa: E402

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
COLOUR = {"optimum": "#257de0", "paper_no_preheat": "#f47230", "paper_preheat": "#00b894"}
LABEL = {"electricity_rs_kwh": "Electricity price, ₹/kWh", "gas_usd_mmbtu": "Gas price, $/MMBtu", "boiler_eff": "Boiler efficiency",
         "hours": "Hours per year", "capex_factor": "Equipment cost factor", "poly_eff": "Compressor efficiency"}
STYLE = {"font.family": "DejaVu Sans", "font.size": 9, "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2,
         "ytick.color": INK2, "axes.edgecolor": AXIS, "axes.spines.top": False, "axes.spines.right": False,
         "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.7, "axes.axisbelow": True, "savefig.dpi": 200,
         "lines.linewidth": 2, "lines.solid_capstyle": "round"}


def _save(fig, name):
    fig.tight_layout()
    fig.savefig(FIGURES / name)
    plt.close(fig)


def _dot(ax, x, y, colour, text, dx=7, dy=6, **kw):
    ax.plot([x], [y], "o", ms=8, color=colour, mec="white", mew=1.8, zorder=5)
    ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points", weight="bold", **kw)


def profile(cols):
    b, i = cols["packages"][0], cols["independent"]
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    n = np.arange(1, len(b["T"]) + 1)
    ax.plot(n, b["T"], color="#257de0", label="DWSIM")
    ax.plot(n[::3], i["T"][::3], "o", ms=5, color="#f47230", mec="white", mew=0.8, label="Independent solver (no DWSIM)")
    ax.axvline(PARAMS["column"]["feed_stage"], color=INK2, lw=1, ls=(0, (6, 4)))
    ax.text(PARAMS["column"]["feed_stage"] + 0.6, 322, "Feed, stage 25", color=INK2)
    ax.set(xlabel="Stage (1 = condenser, 51 = reboiler)", ylabel="Temperature (K)")
    ax.legend(frameon=False, loc="upper left")
    _save(fig, "column_profile.png")


def pressure(cases, base, designs):
    f = cases[cases.tag.isin(["frontier", "partial"])].sort_values("P_out")
    r = eco.evaluate(f, base)
    best = eco.evaluate(designs["optimum"], base)
    fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.9))
    for ax, k, lab in zip(axs, ("co2_cut_pct", "npv_cr"), ("CO2 cut, India's grid (%)", "10-year net present value (₹ crore)"),
                          strict=True):
        ax.plot(f.P_out, r[k], color=COLOUR["optimum"])
        ax.set(xlabel="Compressor outlet pressure (atm)", ylabel=lab)
        _dot(ax, designs["optimum"]["P_out"], float(best[k]), COLOUR["optimum"], f"{float(best[k]):.0f}{'%' if 'co2' in k else ''}")
        ax.set_ylim(top=float(best[k]) * 1.22)
    axs[0].annotate("Below 15 atm the vapour\nno longer condenses fully", (13.7, 14), xytext=(17, 6), color=INK2, fontsize=8)
    _save(fig, "pressure_tradeoff.png")


def grid(designs, base):
    fig, ax = plt.subplots(figsize=(6.6, 3.5))
    g = np.linspace(0, 1.1, 23)
    for k, d in designs.items():
        ax.plot(g, eco.evaluate(d, base, grid_t_mwh=g)["co2_cut_pct"], color=COLOUR[k], label=analyse.NAMES[k])
        y = float(eco.evaluate(d, base)["co2_cut_pct"])
        _dot(ax, PARAMS["carbon"]["grid_t_mwh"]["base"], y, COLOUR[k], f"{y:.0f}%", 7, 5)
    ax.axhline(0, color=INK2, lw=1)
    c = PARAMS["carbon"]
    for x, t in ((c["grid_us_paper"], "US grid\n0.37"), (c["grid_t_mwh"]["base"], "India average\n0.675"),
                 (c["grid_operating_margin"], "India operating\nmargin 0.963")):
        ax.axvline(x, color=INK2, lw=1, ls=(0, (6, 4)))
        ax.text(x, 104, t, ha="center", va="bottom", color=INK2, fontsize=8)
    ax.set(xlim=(0, 1.1), ylim=(-40, 102), xlabel="Grid emission factor (t CO2 per MWh)", ylabel="CO2 cut against steam (%)")
    ax.legend(frameon=True, facecolor="white", edgecolor="none", framealpha=1, loc="lower left")
    _save(fig, "co2_vs_grid.png")


def decision_map(designs, base):
    e, g = np.meshgrid(np.linspace(4, 14, 101), np.linspace(4, 18, 101))
    z = eco.evaluate(designs["optimum"], base, electricity_rs_kwh=e, gas_usd_mmbtu=g)["payback_y"]
    edges = [0, 1.5, 2, 3, 5, 1e9]
    fig, ax = plt.subplots(figsize=(6.6, 3.5))
    m = ax.pcolormesh(e, g, np.minimum(z, 1e8), shading="nearest", norm=BoundaryNorm(edges, 5),
                      cmap=ListedColormap(["#0f4a96", "#1b64be", "#338ced", "#84b9f3", "#e7e7e7"]))
    cb = fig.colorbar(m, ax=ax, spacing="uniform", ticks=[0.75, 1.75, 2.5, 4, 5e8])
    cb.ax.set_yticklabels(["under 1.5", "1.5 to 2", "2 to 3", "3 to 5", "over 5 or never"])
    cb.ax.tick_params(length=0)
    cb.outline.set_visible(False)
    cb.set_label("Payback (years)")
    v = eco.base_values()
    ax.plot(v["electricity_rs_kwh"], v["gas_usd_mmbtu"], "o", ms=9, color="white", mec=INK, mew=1.5)
    ax.annotate("Base case", (v["electricity_rs_kwh"], v["gas_usd_mmbtu"]), xytext=(9, -3), textcoords="offset points",
                color="white", weight="bold")
    ax.grid(False)
    ax.set(xlabel="Electricity price (₹ per kWh)", ylabel="Gas price ($ per MMBtu)")
    _save(fig, "decision_map.png")


def tornado(summary):
    rows = [r for r in summary["tornado"] if r["input"] != "grid_t_mwh"][::-1]
    base = float(summary["designs"]["optimum"]["result"]["npv_cr"])
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    for i, r in enumerate(rows):
        for side, colour in (("low", "#84b9f3"), ("high", "#1b64be")):
            v = r[f"npv_{side}"]
            ax.barh(i, v - base, left=base, height=0.55, color=colour, edgecolor="white", lw=1.5)
            ax.annotate(f"{r[side]:g}", (v, i), xytext=(4 if v > base else -4, 0), textcoords="offset points", va="center",
                        ha="left" if v > base else "right", fontsize=8, color=INK2)
    ax.axvline(base, color=INK2, lw=1)
    ax.set_yticks(range(len(rows)), [LABEL[r["input"]] for r in rows])
    ax.set(xlabel="10-year net present value (₹ crore); labels show the input value", xlim=(-20, 185))
    ax.grid(axis="y", visible=False)
    _save(fig, "tornado.png")


def uncertainty(designs, base):
    _, _, out = analyse.monte_carlo(designs, base)
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    x = np.linspace(0, 10, 201)
    for k, r in out.items():
        ax.plot(x, [(r["payback_y"] <= t).mean() * 100 for t in x], color=COLOUR[k], label=analyse.NAMES[k])
    ax.set(xlim=(0, 10), ylim=(0, 102), xlabel="Payback (years)", ylabel="Scenarios that pay back\nwithin this time (%)")
    ax.legend(frameon=False, loc="lower right")
    _save(fig, "payback_uncertainty.png")


def main():
    FIGURES.mkdir(exist_ok=True)
    cols, cases, designs, _ = analyse.load()
    base = cols["packages"][0]
    with plt.rc_context(STYLE):
        profile(cols)
        pressure(cases, base, designs)
        grid(designs, base)
        decision_map(designs, base)
        tornado(json.loads((RESULTS / "summary.json").read_text()))
        uncertainty(designs, base)
