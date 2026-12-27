"""Checks that need no DWSIM: hand calculations, conservation laws and the saved results."""
import json
import math

import numpy as np
import pandas as pd
import pytest

from hpretrofit import analyse
from hpretrofit import economics as eco
from hpretrofit import independent as ind
from hpretrofit.config import ATM, PARAMS, RESULTS, tariff_rs_kwh

HP = PARAMS["heat_pump"]


@pytest.fixture(scope="module")
def data():
    cols, cases, designs, opt = analyse.load()
    return dict(cols=cols, base=cols["packages"][0], cases=cases, designs=designs, opt=opt,
                summary=json.loads((RESULTS / "summary.json").read_text()))


# ---- conservation laws on the DWSIM results
def test_column_component_balance(data):
    c, col = data["base"], PARAMS["column"]
    for i, z in enumerate(col["feed_z"].values()):
        out = col["distillate_kmol_h"] * c["x_dist"][i] + col["bottoms_kmol_h"] * c["x_bott"][i]
        assert out == pytest.approx(500 * z, rel=1e-4)


def test_heat_pump_loop_closes_on_the_column(data):
    """Heat removed from the overhead must equal the old condenser duty plus the compressor work,
    and the drum must return to the old drum temperature. Otherwise the column would see a change."""
    base, d = data["base"], data["cases"]
    d = d[(d.P_top == 7.735)]
    assert np.allclose(d.Q_reb + d.Q_trim, base["Q_cond"] + d.W, rtol=1.5e-3)
    assert np.allclose(d.T_drum, base["T_drum"], atol=0.02)


def test_compressor_against_independent_model(data):
    d = data["cases"]
    assert (abs(d.W / d.W_check - 1) < 0.02).all()
    assert (abs(d.T_discharge - d.T_discharge_check) < 2.5).all()


def test_no_simulated_case_was_dropped_silently():
    raw = pd.read_csv(RESULTS / "cases.csv")
    assert len(raw) >= 300 and raw.ok.all()


# ---- validation targets set in the project plan
def test_published_duties_within_5_pct_and_power_within_10(data):
    for r in data["summary"]["paper_check"]:
        limit = 10 if "Compressor" in r["quantity"] else 5
        assert abs(r["diff_pct"]) < limit, r


def test_independent_column_agrees_with_dwsim(data):
    a, b = ind.solve_column(), data["base"]
    assert a["Q_reb"] == pytest.approx(b["Q_reb"], rel=0.01)
    assert a["Q_cond"] == pytest.approx(b["Q_cond"], rel=0.01)
    assert np.allclose(a["T"], b["T"], atol=0.5)


# ---- design limits
def test_best_design_meets_every_limit(data):
    d = data["designs"]["optimum"]
    assert d["gap_reb"] >= HP["min_approach_K"] - 0.01
    assert d["gap_pre"] >= HP["min_approach_K"] - 0.01
    assert d["margin"] >= HP["min_condensing_margin_K"] - 0.01
    assert d["superheat"] >= HP["min_superheat_K"]
    assert d["P_out"] / d["P_top"] <= HP["max_pressure_ratio"]
    assert d["T_discharge"] <= HP["max_discharge_K"]
    assert d["vapour_left"] < 1e-3


def test_no_simulated_feasible_case_beats_the_optimum(data):
    d, base = data["cases"], data["base"]
    same_plant = (d.P_top == 7.735) & (d.poly_eff == HP["poly_eff"])
    ok = d[same_plant & (d.gap_reb > 9.999) & (d.gap_pre > 9.999) & (d.margin > 0.999)]
    assert len(ok) > 50
    best = eco.evaluate(data["designs"]["optimum"], base)
    r = eco.evaluate(ok, base)
    assert r["npv_cr"].max() <= best["npv_cr"] + 0.02
    assert r["co2_cut_pct"].max() <= best["co2_cut_pct"] + 0.02


def test_fast_model_was_confirmed(data):
    assert max(abs(v) for v in data["opt"]["fast_model"]["confirm_gap_pct"].values()) < 0.5


# ---- economics by hand
CASE = dict(W=1000.0, Q_reb=8000.0, P_out=16.0, A_reb=500.0, A_pre=0.0)
BASE = dict(Q_reb=10000.0, Q_cond=9800.0)


def test_running_cost_by_hand():
    r = eco.evaluate(CASE, BASE, electricity_rs_kwh=8.0, gas_usd_mmbtu=10.0, boiler_eff=0.85, hours=8000)
    steam = 10 / 1.05506 / 0.901 / 0.85 * 92.35
    cool = 0.354 * 92.35
    before = (10000 * steam + 9800 * cool) * 28.8
    after = 1000 / 0.98 * 8000 * 8 + (2000 * steam + 2800 * cool) * 28.8
    assert r["saving_cr"] + 0.03 * r["capex_cr"] == pytest.approx((before - after) / 1e7, rel=1e-9)


def test_capital_cost_by_hand():
    usd = 1622 / 280 * (658.27 * 1000 ** 0.82 * 3.11 + 474.668 * 500 ** 0.65 * (2.29 + 1.35 + 0.25))
    assert eco.evaluate(CASE, BASE)["capex_cr"] == pytest.approx(usd * 1.2 * 92.35 / 1e7, rel=1e-9)


def test_co2_by_hand():
    r = eco.evaluate(CASE, BASE, grid_t_mwh=0.7)
    steam_ef = 56.1 / 0.85 * 3.6 / 1000
    assert r["co2_t_h"] == pytest.approx(1 / 0.98 * 0.7 + 2 * steam_ef, rel=1e-9)
    at_breakeven = eco.evaluate(CASE, BASE, grid_t_mwh=float(r["breakeven_grid"]))
    assert at_breakeven["co2_cut_pct"] == pytest.approx(0, abs=1e-9)


def test_surplus_heat_is_bypassed():
    r = eco.evaluate({**CASE, "Q_reb": 12500.0}, BASE)
    assert r["steam_kw"] == pytest.approx(0)
    assert r["power_kw"] == pytest.approx(1000 * 0.8 / 0.98)


def test_paper_economics_are_reproduced(data):
    """All six totals of Table 4 in Coelho et al. 2026, from the paper's duties and the equations used here."""
    assert eco.compressor_usd(3185) / 1e6 == pytest.approx(8.842, rel=0.005)
    assert eco.compressor_usd(2236) / 1e6 == pytest.approx(6.616, rel=0.005)
    rows = analyse.paper_costs(data["designs"])
    assert len(rows) == 6
    for r in rows:
        assert abs(r["diff_pct"]) < (3 if r["item"] == "capex" else 0.5), r


def test_heat_duties_against_independent_model(data):
    gaps = analyse.duty_gaps(data["designs"], data["base"])
    assert gaps["Q_reb"] < 0.5 and gaps["Q_pre"] < 2 and gaps["Q_trim"] < 2


def test_conclusion_holds_with_another_property_method(data):
    pr, srk = data["summary"]["designs"], data["summary"]["srk"]
    for k in srk:
        assert srk[k]["co2_cut_pct"] == pytest.approx(pr[k]["result"]["co2_cut_pct"], abs=1.5)
        assert srk[k]["payback_y"] == pytest.approx(pr[k]["result"]["payback_y"], abs=0.2)


def test_tariff_by_hand():
    t = PARAMS["economics"]["tariff"]
    by_hand = (4.30 * 0.98 + 2.45 + (8 * 0.85 - 6 * 0.60) / 24 + 475 * 12 / (8000 * 0.97)) * 1.15
    assert tariff_rs_kwh(t, 8000) == pytest.approx(by_hand)


def test_efficiency_shortcut_matches_dwsim(data):
    """The uncertainty run scales compressor work instead of calling DWSIM. Check that against DWSIM."""
    for _, d in data["cases"][data["cases"].tag == "efficiency"].iterrows():
        fast = eco.evaluate(data["designs"]["optimum"], data["base"], poly_eff=d.poly_eff)
        true_power = d.W / HP["motor_eff"]
        assert fast["power_kw"] == pytest.approx(true_power, rel=0.01)
        assert fast["heat_kw"] == pytest.approx(d.Q_reb, rel=0.002)


# ---- independent property model
def test_isobutane_boiling_point():
    assert ind.flasher.flash(VF=0, P=ATM, zs=[1, 0, 0]).T == pytest.approx(261.4, abs=1.0)   # NIST 261.4 K


def test_n_butane_vapour_pressure():
    assert ind.flasher.flash(VF=0, T=345.0, zs=[0, 1, 0]).P / 1e5 == pytest.approx(8.6, rel=0.03)


def test_preheater_area_by_hand():
    a, gap = ind.preheater_area(100, 330, 340, 350, 345)
    assert gap == 10
    assert a == pytest.approx(100 / (0.2 * (5 / math.log(15 / 10))))


def test_summary_is_current(data):
    """summary.json must match the present params.yaml. If this fails, run: python -m hpretrofit analyse"""
    fresh = eco.evaluate(data["designs"]["optimum"], data["base"])
    saved = data["summary"]["designs"]["optimum"]["result"]
    for k in ("npv_cr", "co2_cut_pct", "payback_y"):
        assert float(fresh[k]) == pytest.approx(saved[k], rel=1e-6)
