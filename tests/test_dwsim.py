"""Live checks against DWSIM. Skipped when DWSIM is not installed."""
import json

import pytest

from hpretrofit.config import MODEL, PARAMS, RESULTS

try:
    from hpretrofit import dwsim_engine as dw
except Exception as reason:  # DWSIM or .NET missing
    pytest.skip(f"DWSIM not available: {reason}", allow_module_level=True)


@pytest.fixture(scope="module")
def base():
    return dw.Column(dw.new_flowsheet()).solve()


def test_column_reproduces_saved_result(base):
    saved = json.loads((RESULTS / "columns.json").read_text())["packages"][0]
    assert base["Q_reb"] == pytest.approx(saved["Q_reb"], rel=1e-5)
    assert base["x_dist"] == pytest.approx(saved["x_dist"], abs=1e-5)


def test_best_design_reproduces_saved_result(base):
    saved = json.loads((RESULTS / "optimum.json").read_text())["confirmed"]
    flow = PARAMS["column"]["distillate_kmol_h"] * (PARAMS["column"]["reflux"] + 1) / 3.6
    hp = dw.HeatPump(dw.new_flowsheet(), base["x_dist"], flow)
    hp.solve(24.0, 344.0, 355.0)                     # come from another state: the answer must not depend on it
    r = hp.solve(saved["P_out"], saved["T_suction"], saved["T_hot_out"])
    assert r["W"] == pytest.approx(saved["W"], rel=1e-3)
    assert r["Q_reb"] == pytest.approx(saved["Q_reb"], rel=1e-3)


def test_srk_design_reproduces_saved_result():
    column = json.loads((RESULTS / "columns.json").read_text())["packages"][1]
    saved = json.loads((RESULTS / "srk_check.json").read_text())["designs"]["optimum"]
    flow = PARAMS["column"]["distillate_kmol_h"] * (PARAMS["column"]["reflux"] + 1) / 3.6
    r = dw.HeatPump(dw.new_flowsheet("SRK"), column["x_dist"], flow).solve(saved["P_out"], saved["T_suction"], saved["T_hot_out"])
    assert r["W"] == pytest.approx(saved["W"], rel=1e-3)
    assert r["Q_reb"] == pytest.approx(saved["Q_reb"], rel=1e-3)


def test_delivered_file_opens_and_holds_the_design():
    fs = dw.load_file(MODEL / "deisobutanizer_heat_pump.dwxmz")
    saved = json.loads((RESULTS / "optimum.json").read_text())["confirmed"]
    k101 = fs.GetFlowsheetSimulationObject("K-101").GetAsObject()
    assert abs(k101.DeltaQ) == pytest.approx(saved["W"], rel=1e-3)
    assert fs.GetFlowsheetSimulationObject("T-101") is not None
