"""Builds dashboard.html, one self-contained page, from results/ and the files in web/."""
import json

import pandas as pd

from . import analyse, diagram
from . import economics as eco
from .config import PARAMS, ROOT

COLS = ["P_out", "W", "Q_reb", "A_reb", "A_pre", "T_discharge"]


def page_data():
    cols, cases, designs, _ = analyse.load()
    base, e, v = cols["packages"][0], PARAMS["economics"], eco.base_values()
    front = cases[cases.tag == "frontier"].sort_values("P_out")[COLS]
    pick = pd.DataFrame(designs).T[COLS].astype(float)
    return dict(
        points=front.round(3).to_dict("records"), designs=pick.round(3).to_dict("index"), names=analyse.NAMES,
        base=dict(elec=v["electricity_rs_kwh"], gas=v["gas_usd_mmbtu"], grid=v["grid_t_mwh"], capex=1.0),
        k=dict(Q_reb=base["Q_reb"], Q_cond=base["Q_cond"], motor_eff=PARAMS["heat_pump"]["motor_eff"], hours=v["hours"],
               boiler_eff=v["boiler_eff"], fuel_kg_gj=v["fuel_kg_gj"],
               **{n: e[n] for n in ("ms_index", "contingency", "rs_per_usd", "cooling_usd_gj", "maintenance_frac", "discount", "years")}))


def main():
    d = page_data()
    best = d["designs"]["optimum"]
    flow = diagram.svg(dict(power="", heat="", steam="", discharge="", condensate="80 °C liquid", overhead="55 °C vapour"))
    page = (ROOT / "web" / "template.html").read_text(encoding="utf-8")
    for key, value in {"/*PFD_CSS*/": diagram.CSS, "<!--PFD-->": flow, "/*MODEL*/": (ROOT / "web" / "model.js").read_text(encoding="utf-8"),
                       "/*DATA*/": json.dumps(d), "{{PMIN}}": f"{best['P_out']:.1f}"}.items():
        if key not in page:
            raise ValueError(f"{key} is missing from web/template.html")
        page = page.replace(key, value)
    (ROOT / "dashboard.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
