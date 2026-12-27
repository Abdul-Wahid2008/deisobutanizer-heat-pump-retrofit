"""Turns the DWSIM cases into designs, cost, CO2, uncertainty and break-even results. Does not need DWSIM."""
import json

import numpy as np
import pandas as pd

from . import economics as eco
from .config import PARAMS, RESULTS

C = PARAMS["carbon"]
NAMES = {"paper_no_preheat": "Published, no preheater", "paper_preheat": "Published, with preheater",
         "optimum": "This study"}


def load():
    cols = json.loads((RESULTS / "columns.json").read_text())
    cases = pd.read_csv(RESULTS / "cases.csv")
    opt = json.loads((RESULTS / "optimum.json").read_text())
    designs = {t: cases[cases.tag == t].iloc[0].to_dict() for t in ("paper_no_preheat", "paper_preheat")}
    designs["optimum"] = opt["confirmed"]
    return cols, cases[cases.ok], designs, opt


def monte_carlo(designs, base, n=20000, seed=11):
    """Triangular distributions on every uncertain input; the same draws are used for every design."""
    rng = np.random.default_rng(seed)
    draws = {k: rng.triangular(*r, n) for k, r in eco.ranges().items()}
    out = {k: eco.evaluate(d, base, **draws) for k, d in designs.items()}
    stats = {}
    for k, r in out.items():
        q = lambda x: [float(v) for v in np.percentile(x, (10, 50, 90))]  # noqa: E731
        stats[k] = dict(payback_p10_p50_p90=q(r["payback_y"]), npv_p10_p50_p90=q(r["npv_cr"]),
                        co2_cut_p10_p50_p90=q(r["co2_cut_pct"]), chance_npv_positive=float((r["npv_cr"] > 0).mean()),
                        chance_payback_under_4y=float((r["payback_y"] < 4).mean()))
    best = np.argmax([out[k]["npv_cr"] for k in designs], axis=0)
    stats["optimum"]["chance_best_npv"] = float((best == list(designs).index("optimum")).mean())
    return stats, draws, out


def tornado(design, base):
    rows = []
    for k, (lo, _, hi) in eco.ranges().items():
        r = [eco.evaluate(design, base, **{k: v}) for v in (lo, hi)]
        rows.append(dict(input=k, low=lo, high=hi, npv_low=float(r[0]["npv_cr"]), npv_high=float(r[1]["npv_cr"]),
                         payback_low=float(r[0]["payback_y"]), payback_high=float(r[1]["payback_y"])))
    return sorted(rows, key=lambda r: -abs(r["npv_high"] - r["npv_low"]))


def main():
    cols, cases, designs, opt = load()
    base = cols["packages"][0]
    v = eco.base_values()
    table = {k: {n: float(x) for n, x in eco.evaluate(d, base).items()} for k, d in designs.items()}
    best = designs["optimum"]
    stats, draws, mc = monte_carlo(designs, base)
    pd.DataFrame({**draws, "payback_y": mc["optimum"]["payback_y"], "npv_cr": mc["optimum"]["npv_cr"],
                  "co2_cut_pct": mc["optimum"]["co2_cut_pct"]}).to_csv(RESULTS / "monte_carlo.csv.gz", index=False,
                                                                       float_format="%.5g")

    grids = dict(us_paper=C["grid_us_paper"], india_average=C["grid_t_mwh"]["base"],
                 india_combined_margin=C["grid_combined_margin"], india_operating_margin=C["grid_operating_margin"])
    coal = dict(fuel_kg_gj=C["coal_kg_gj"], boiler_eff=C["coal_boiler_eff"])
    co2 = {k: {**{g: float(eco.evaluate(d, base, grid_t_mwh=x)["co2_cut_pct"]) for g, x in grids.items()},
               "coal_steam": float(eco.evaluate(d, base, **coal)["co2_cut_pct"])} for k, d in designs.items()}

    f = cases[cases.tag == "frontier"].sort_values("P_out")
    e = eco.evaluate(f, base)
    heat, power = np.asarray(e["heat_kw"]), np.asarray(e["power_kw"])
    pd.DataFrame(dict(P_out=f.P_out.to_numpy(), W=f.W.to_numpy(), Q_reb=f.Q_reb.to_numpy(), A_reb=f.A_reb.to_numpy(),
                      A_pre=f.A_pre.to_numpy(), power_kw=power, heat_kw=heat, steam_kw=e["steam_kw"], co2_cut_pct=e["co2_cut_pct"],
                      npv_cr=e["npv_cr"], payback_y=e["payback_y"], capex_cr=e["capex_cr"],
                      marginal_cop=np.gradient(heat, power))).to_csv(RESULTS / "frontier.csv", index=False, float_format="%.6g")

    low = []
    for c, (_, d) in zip(cols["pressure"][:-1], cases[cases.tag == "low_pressure"].iterrows(), strict=False):
        r = eco.evaluate(d, base | dict(Q_reb=c["Q_reb"], Q_cond=c["Q_cond"]))
        steam_only = eco.steam_t_mwh(v) * base["Q_reb"] / 1000
        low.append(dict(P_top=c["P_top"], reflux=c["reflux"], Q_reb=c["Q_reb"], T_drum=c["T_drum"], flood=c["flood"],
                        power_kw=float(r["power_kw"]), steam_kw=float(r["steam_kw"]), trim_kw=float(r["trim_kw"]),
                        co2_t_h=float(r["co2_t_h"]), co2_cut_pct=float(100 * (1 - r["co2_t_h"] / steam_only)),
                        trim_ua=float(r["trim_kw"]) / (c["T_drum"] - 310), base_ua=base["Q_cond"] / (base["T_drum"] - 310)))

    be = {n: eco.breakeven(best, base, n, *lim) for n, lim in
          dict(gas_usd_mmbtu=(1, 30), electricity_rs_kwh=(1, 60), capex_factor=(0.1, 20)).items()}
    kw = best["W"]
    summary = dict(
        base=dict(Q_reb=base["Q_reb"], Q_cond=base["Q_cond"], T_bottom=base["T_bottom"], flood=base["flood"],
                  co2_t_h=base["Q_reb"] * eco.steam_t_mwh(v) / 1000, steam_rs_gj=eco.steam_rs_gj(v),
                  electricity_rs_kwh=v["electricity_rs_kwh"], steam_t_mwh=eco.steam_t_mwh(v)),
        names=NAMES, designs={k: dict(case=designs[k], result=table[k]) for k in designs}, co2_cut_by_grid=co2,
        monte_carlo=stats, tornado=tornado(best, base), breakeven=be, low_pressure=low,
        breakeven_steam_rs_gj=eco.steam_rs_gj({**v, "gas_usd_mmbtu": be["gas_usd_mmbtu"]}) if be["gas_usd_mmbtu"] else None,
        required_marginal_cop=v["grid_t_mwh"] / eco.steam_t_mwh(v),
        required_marginal_cop_cost=v["electricity_rs_kwh"] / (eco.steam_rs_gj(v) * 0.0036),
        carbon_credit_cr_at_750=table["optimum"]["co2_saved_kt_y"] * 1000 * 750 / 1e7,
        cost_check=dict(paper_correlation_musd=eco.compressor_usd(kw) / 1e6, turton_musd=eco.compressor_usd_turton(kw) / 1e6),
        paper_check=paper_check(cols, designs), cases=dict(total=len(cases), sample=int((cases.tag == "sample").sum()),
                                                           worst_power_gap_pct=float((abs(cases.W / cases.W_check - 1)).max() * 100)),
        fast_model=opt["fast_model"], optimum_alternatives=opt["alternatives"])
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=1, default=float), encoding="utf-8")
    return summary


def paper_check(cols, designs):
    """Published value, this model, difference in %. The paper's compressor figures are electrical input
    (its electricity cost only adds up that way), so shaft power is divided by the motor efficiency."""
    b, i, m = cols["packages"][0], cols["independent"], PARAMS["heat_pump"]["motor_eff"]
    rows = [("Reboiler duty, MW", 10.626, b["Q_reb"] / 1000, i["Q_reb"] / 1000),
            ("Condenser duty, MW", 10.386, b["Q_cond"] / 1000, i["Q_cond"] / 1000),
            ("Isobutane in distillate, mol%", 91.27, 100 * b["x_dist"][0], 100 * i["x_dist"][0]),
            ("Bottoms temperature, K", 345.0, b["T_bottom"], i["T_bottom"]),
            ("Compressor power, with preheater, MW", 2.236, designs["paper_preheat"]["W"] / m / 1000,
             designs["paper_preheat"]["W_check"] / m / 1000),
            ("Compressor power, no preheater, MW", 3.185, designs["paper_no_preheat"]["W"] / m / 1000,
             designs["paper_no_preheat"]["W_check"] / m / 1000)]
    return [dict(quantity=q, published=p, dwsim=d, independent=x, diff_pct=100 * (d / p - 1)) for q, p, d, x in rows]


if __name__ == "__main__":
    main()
