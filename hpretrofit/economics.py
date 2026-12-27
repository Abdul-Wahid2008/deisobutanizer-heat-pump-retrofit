"""Capital cost, running cost and CO2. Works on numbers, arrays or DataFrame columns alike.

Equipment correlations are Table 1 of Coelho et al. 2026 (Marshall & Swift scaled).
"""
import copy

import numpy as np

from .config import PARAMS

MMBTU_GJ, HHV_TO_LHV = 1.05506, 0.901


def base_values(params=PARAMS):
    """The uncertain inputs at their base values, as a flat dict that callers may override."""
    e, c = params["economics"], params["carbon"]
    v = {k: e[k]["base"] for k in ("electricity_rs_kwh", "gas_usd_mmbtu", "boiler_eff", "hours", "capex_factor")}
    v["grid_t_mwh"] = c["grid_t_mwh"]["base"]
    v["fuel_kg_gj"] = c["fuel_kg_gj"]
    v["poly_eff"] = params["heat_pump"]["poly_eff"]
    return v


def ranges(params=PARAMS):
    e, c = params["economics"], params["carbon"]
    r = {k: copy.deepcopy(e[k]) for k in
         ("electricity_rs_kwh", "gas_usd_mmbtu", "boiler_eff", "hours", "capex_factor")}
    r["grid_t_mwh"] = copy.deepcopy(c["grid_t_mwh"])
    r["poly_eff"] = dict(low=0.68, base=params["heat_pump"]["poly_eff"], high=0.80)
    return {k: (d["low"], d["base"], d["high"]) for k, d in r.items()}


def steam_rs_gj(v, rs_per_usd=PARAMS["economics"]["rs_per_usd"]):
    """Fuel cost of one GJ of steam heat. Gas is sold on gross heating value; boiler efficiency is on net."""
    return v["gas_usd_mmbtu"] / MMBTU_GJ / HHV_TO_LHV / v["boiler_eff"] * rs_per_usd


def steam_t_mwh(v):
    return v["fuel_kg_gj"] / v["boiler_eff"] * 3.6 / 1000


def compressor_usd(kw, ms=PARAMS["economics"]["ms_index"]):
    return ms / 280 * 658.27 * kw ** 0.82 * (2.11 + 1)


def exchanger_usd(area, fd, fp, ms=PARAMS["economics"]["ms_index"]):
    return ms / 280 * 474.668 * area ** 0.65 * (2.29 + fd + fp)


def compressor_usd_turton(kw, cepci=800.0):
    """Second opinion: Turton et al. centrifugal compressor, carbon steel, 450-3000 kW, no driver."""
    lg = np.log10(kw)
    return 10 ** (2.2897 + 1.3604 * lg - 0.1027 * lg ** 2) * 2.7 * cepci / 397


def evaluate(case, column, params=PARAMS, **changes):
    """case: W, Q_reb, P_out, A_reb, A_pre. column: Q_reb, Q_cond of the steam-heated base (all kW, m2).

    The existing steam reboiler covers any heat the heat pump does not deliver. If the heat pump could
    deliver more than needed, the surplus overhead vapour bypasses it.
    """
    e = params["economics"]
    v = {**base_values(params), **changes}
    q_need, q_cond = column["Q_reb"], column["Q_cond"]
    w0 = np.asarray(case["W"], float)
    w = w0 * params["heat_pump"]["poly_eff"] / v["poly_eff"]
    q_hp = np.asarray(case["Q_reb"], float) + (w - w0)    # hot outlet state is fixed, so the heat follows the work
    use = np.minimum(1.0, q_need / q_hp)
    power, steam = w * use / params["heat_pump"]["motor_eff"], q_need - q_hp * use
    trim = q_cond + w * use - q_hp * use
    a_reb, a_pre = np.asarray(case["A_reb"], float) * use, np.asarray(case["A_pre"], float) * use
    fp = np.where(np.asarray(case["P_out"], float) > 27.2, 0.52, 0.25)
    pre = np.where(a_pre > 0, exchanger_usd(np.maximum(a_pre, 1e-9), 0.8, 0.25), 0.0)
    parts = dict(compressor=compressor_usd(w * use), reboiler=exchanger_usd(a_reb, 1.35, fp), preheater=pre)
    to_cr = e["rs_per_usd"] / 1e7
    capex = sum(parts.values()) * v["capex_factor"] * (1 + e["contingency"]) * to_cr
    gj = 3.6e-3 * v["hours"]                              # kW held for a year -> GJ
    rs_steam, rs_cool = steam_rs_gj(v), e["cooling_usd_gj"] * e["rs_per_usd"]
    base_cost = (q_need * rs_steam + q_cond * rs_cool) * gj / 1e7
    cost = (power * v["hours"] * v["electricity_rs_kwh"] + (steam * rs_steam + trim * rs_cool) * gj) / 1e7
    saving = base_cost - cost - e["maintenance_frac"] * capex
    annuity = sum((1 + e["discount"]) ** -i for i in range(1, e["years"] + 1))
    ef = steam_t_mwh(v)
    co2, co2_base = (power * v["grid_t_mwh"] + steam * ef) / 1000, q_need * ef / 1000
    with np.errstate(divide="ignore", invalid="ignore"):
        payback = np.where(saving > 0, capex / saving, np.inf)
    return dict(power_kw=power, heat_kw=q_hp * use, steam_kw=steam, trim_kw=trim, capex_cr=capex,
                saving_cr=saving, payback_y=payback, npv_cr=saving * annuity - capex, co2_t_h=co2,
                co2_cut_pct=100 * (1 - co2 / co2_base), co2_saved_kt_y=(co2_base - co2) * v["hours"] / 1000,
                cop=q_hp * use / power, breakeven_grid=(co2_base * 1000 - steam * ef) / power,
                **{f"{k}_cr": x * v["capex_factor"] * (1 + e["contingency"]) * to_cr for k, x in parts.items()})


def breakeven(case, column, name, lo, hi, params=PARAMS, **changes):
    """Value of one input at which NPV is zero, by bisection. None if NPV keeps one sign."""
    f = lambda x: float(evaluate(case, column, params, **{**changes, name: x})["npv_cr"])  # noqa: E731
    a, b = f(lo), f(hi)
    if a * b > 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if f(mid) * a > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
