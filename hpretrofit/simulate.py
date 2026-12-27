"""Runs DWSIM: base column, column study, heat pump cases. Writes everything the analysis needs to results/."""
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
import pandas as pd
from scipy.stats import qmc

from . import independent as ind
from .config import MODEL, PARAMS, RESULTS

COL, HP = PARAMS["column"], PARAMS["heat_pump"]
WORKERS = 4
MAX_POWER_GAP = 0.02      # DWSIM's compressor can fail near the dew point; the independent model catches it
_hp = {}


def _pool():
    return ProcessPoolExecutor(WORKERS, mp_context=get_context("spawn"))   # one DWSIM per process


def write_json(name, data):
    (RESULTS / name).write_text(json.dumps(data, indent=1, default=float), encoding="utf-8")


def run_column(spec):
    from . import dwsim_engine as dw
    package, reflux, p_top = spec
    c = dw.Column(dw.new_flowsheet(package), reflux, p_top).solve()
    c.update(package=package, reflux=reflux or COL["reflux"], P_top=p_top or COL["P_top_atm"])
    c["flood"], c["flood_stage"] = ind.flooding(c)
    return c


def run_pressure(p_top, target):
    """Reflux that keeps the distillate purity at the base value when the column pressure changes."""
    r0, r1 = COL["reflux"], COL["reflux"] - 0.4
    c0 = run_column(("PR", r0, p_top))
    if abs(c0["x_dist"][0] - target) < 1e-6:
        return c0
    for _ in range(12):
        c1 = run_column(("PR", r1, p_top))
        f0, f1 = c0["x_dist"][0] - target, c1["x_dist"][0] - target
        if abs(f1) < 2e-6:
            return c1
        r0, c0, r1 = r1, c1, r1 - f1 * (r1 - r0) / (f1 - f0)
    raise RuntimeError(f"purity not matched at {p_top} atm")


def run_case(job):
    """One heat pump case: DWSIM for the balances, the independent model for areas and margins."""
    from . import dwsim_engine as dw
    tag, p_out, t_suc, t_hot, x, flow, t_boil, p_top, eff = job
    key = (tuple(np.round(x, 9)), round(flow, 6), p_top, eff)
    if key not in _hp:
        _hp.clear()
        _hp[key] = dw.HeatPump(dw.new_flowsheet(), x, flow, eff, p_top)
    hp = _hp[key]
    r = hp.solve(p_out, t_suc, t_hot)
    r.update(tag=tag, P_top=p_top, poly_eff=eff, T_overhead=hp.T_overhead, T_boil=t_boil)
    r["W_check"], r["T_discharge_check"], r["superheat"] = ind.compressor(x, flow, p_top, p_out, t_suc, eff)
    r["A_reb"], r["gap_reb"] = ind.reboiler_area(x, r["Q_reb"], p_out, r["T_discharge"], t_boil, t_hot)
    r["A_pre"], r["gap_pre"] = (ind.preheater_area(r["Q_pre"], hp.T_overhead, t_suc, t_hot, r["T_subcooled"])
                                if t_suc else (0.0, np.nan))
    r["margin"] = ind.bubble_T(x, p_out) - t_hot if p_out < 34 else np.nan
    return r


def jobs_for(column, cases, eff=HP["poly_eff"]):
    flow = COL["distillate_kmol_h"] * (column["reflux"] + 1) / 3.6
    return [(tag, p, ts, th, column["x_dist"], flow, column["T_bottom"], column["P_top"], eff)
            for tag, p, ts, th in cases]


def best_corner(column):
    """Lowest pressure that still meets every limit in params.yaml, with the hottest allowed suction."""
    t_hot = column["T_bottom"] + HP["min_approach_K"]
    return (ind.bubble_P(column["x_dist"], t_hot + HP["min_condensing_margin_K"]), t_hot - HP["min_approach_K"], t_hot)


def sample_cases(column, t_over, n=512, seed=7):
    """Sobol points in (reboiler approach, condensing margin, suction preheat). All of them condense fully."""
    cases = []
    for a, b, c in qmc.Sobol(3, seed=seed).random(n):
        t_hot = column["T_bottom"] + 5 + 10 * a
        margin = 0.5 + 30 * b ** 1.5                      # denser near the condensing limit
        lo, hi = t_over + 8, t_hot - 5     # DWSIM is unreliable with less superheat
        cases.append(("sample", ind.bubble_P(column["x_dist"], t_hot + margin), lo + (hi - lo) * c, t_hot))
    return cases


def run_columns():
    """Three property packages, a reflux sweep, a pressure sweep at constant purity, and the DWSIM-free solver."""
    with _pool() as pool:
        specs = [(k, None, None) for k in ("PR", "SRK", "CS")]
        specs += [("PR", r, None) for r in (6.0, 6.5, 7.5, 8.0)]
        cols = list(pool.map(run_column, specs))
        base = cols[0]
        target = base["x_dist"][0]
        pressures = [6.8, 7.0, 7.25, 7.5]
        by_p = list(pool.map(run_pressure, pressures, [target] * len(pressures)))
        write_json("columns.json", dict(packages=cols[:3], reflux=cols[3:5] + [base] + cols[5:], pressure=by_p + [base],
                                        independent=ind.solve_column()))


def run_cases():
    from . import dwsim_engine as dw
    cols = json.loads((RESULTS / "columns.json").read_text())
    base, by_p = cols["packages"][0], cols["pressure"][:-1]
    with _pool() as pool:
        t_over = dw.HeatPump(dw.new_flowsheet(), base["x_dist"], COL["distillate_kmol_h"] * (COL["reflux"] + 1) / 3.6).T_overhead
        p_best, ts, th = best_corner(base)
        cases = [("paper_no_preheat", 53.71, None, 355.0), ("paper_preheat", 24.52, 344.0, 355.0)]
        cases += [("frontier", p, ts, th) for p in [p_best, *np.arange(np.ceil(p_best * 2) / 2, 20, 0.5), *range(20, 31)]]
        cases += [("partial", p, ts, th) for p in np.linspace(12.5, p_best - 0.05, 14)]
        cases += sample_cases(base, t_over)
        jobs = jobs_for(base, cases)
        jobs += [j for c in by_p for j in jobs_for(c, [("low_pressure", *best_corner(c))])]
        jobs += [j for e in (0.68, 0.76, 0.80) for j in jobs_for(base, [("efficiency", p_best, ts, th)], e)]
        df = pd.DataFrame(pool.map(run_case, jobs, chunksize=8))
    df["ok"] = abs(df.W / df.W_check - 1) <= MAX_POWER_GAP
    df.to_csv(RESULTS / "cases.csv", index=False, float_format="%.6g")
    print(df.groupby("tag").ok.agg(["size", "sum"]).to_string())


def run_srk():
    """The whole design again with Soave-Redlich-Kwong instead of Peng-Robinson: does the answer depend on the choice?"""
    from . import dwsim_engine as dw
    column = json.loads((RESULTS / "columns.json").read_text())["packages"][1]
    x, t_hot = column["x_dist"], column["T_bottom"] + HP["min_approach_K"]
    flow = COL["distillate_kmol_h"] * (COL["reflux"] + 1) / 3.6
    hp = dw.HeatPump(dw.new_flowsheet("SRK"), x, flow)
    best = (ind.bubble_P(x, t_hot + HP["min_condensing_margin_K"], ind.flasher_srk), t_hot - HP["min_approach_K"], t_hot)
    out = {}
    for tag, (p, ts, th) in dict(optimum=best, paper_preheat=(24.52, 344.0, 355.0)).items():
        r = hp.solve(p, ts, th)
        r["A_reb"], _ = ind.reboiler_area(x, r["Q_reb"], p, r["T_discharge"], column["T_bottom"], th)
        r["A_pre"], _ = ind.preheater_area(r["Q_pre"], hp.T_overhead, ts, th, r["T_subcooled"])
        out[tag] = r
    write_json("srk_check.json", dict(column=dict(Q_reb=column["Q_reb"], Q_cond=column["Q_cond"]), designs=out))


def build_file(case, column):
    """One DWSIM file that holds the column and the chosen heat pump, plus its stream table."""
    from . import dwsim_engine as dw
    fs = dw.new_flowsheet()
    dw.Column(fs).solve()
    hp = dw.HeatPump(fs, column["x_dist"], COL["distillate_kmol_h"] * (COL["reflux"] + 1) / 3.6, y0=500)
    r = hp.solve(case["P_out"], case["T_suction"], case["T_hot_out"])
    pd.DataFrame(hp.stream_table()).to_csv(RESULTS / "stream_table.csv", index=False, float_format="%.5g")
    dw.save(fs, MODEL / "deisobutanizer_heat_pump.dwxmz")
    return r


