"""The dashboard repeats the cost equations in JavaScript. This runs both and compares them."""
import json
import shutil
import subprocess

import pytest

from hpretrofit import dashboard
from hpretrofit import economics as eco
from hpretrofit.config import ROOT

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
def test_javascript_matches_python(tmp_path):
    d = dashboard.page_data()
    settings = [d["base"], dict(elec=5.0, gas=7.0, grid=0.963, capex=1.6), dict(elec=12.0, gas=18.0, grid=0.05, capex=0.6)]
    cases = [*d["points"], *d["designs"].values()]
    script = f"""const m = require({json.dumps(str(ROOT / 'web' / 'model.js'))});
    const [cases, settings, k] = {json.dumps([cases, settings, d['k']])};
    console.log(JSON.stringify(settings.map(v => cases.map(c => m.evaluate(c, v, k)))));"""
    (tmp_path / "run.js").write_text(script, encoding="utf-8")
    js = json.loads(subprocess.run([NODE, tmp_path / "run.js"], capture_output=True, text=True, check=True).stdout)
    for v, rows in zip(settings, js, strict=True):
        for c, r in zip(cases, rows, strict=True):
            py = eco.evaluate(c, d["k"], electricity_rs_kwh=v["elec"], gas_usd_mmbtu=v["gas"],
                              grid_t_mwh=v["grid"], capex_factor=v["capex"])
            for a, b in (("npv", "npv_cr"), ("cut", "co2_cut_pct"), ("capex", "capex_cr"), ("power", "power_kw"), ("steam", "steam_kw")):
                assert r[a] == pytest.approx(float(py[b]), rel=1e-9, abs=1e-7)


def test_page_is_current():
    """dashboard.html must hold the present results. If this fails, run: python -m hpretrofit report"""
    before = (ROOT / "dashboard.html").read_text(encoding="utf-8")
    dashboard.main()
    assert (ROOT / "dashboard.html").read_text(encoding="utf-8") == before
