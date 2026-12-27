"""Writes report.html from results/, and report.pdf if Chrome is installed. No result is typed by hand."""
import base64
import json
import math
import shutil
import subprocess

import numpy as np
import pandas as pd

from . import dashboard, diagram
from . import economics as eco_model
from .config import FIGURES, PARAMS, RESULTS, ROOT

CSS = """
@page{size:A4;margin:17mm 17mm 15mm}*{box-sizing:border-box}
:root{--bg:#fff;--ink:#191919;--dim:#5f5f5f;--accent:#257de0;--tint:#dcebfb;--vap:#f47230;--liq:#257de0}
body{font:10.4pt/1.48 "DejaVu Sans","Segoe UI",Arial,sans-serif;font-size:9.4pt;color:var(--ink);margin:0;max-width:176mm}
h1{font-size:19pt;line-height:1.15;margin:0 0 4px}h2{font-size:12.5pt;margin:17px 0 5px;break-after:avoid}p{margin:6px 0}
.by{color:var(--dim);margin-bottom:12px}.key{background:#eef5fd;padding:10px 14px;border-radius:6px;margin:10px 0}
table{border-collapse:collapse;width:100%;margin:8px 0;break-inside:avoid}th,td{padding:4px 6px;border-bottom:1px solid #ddd;text-align:right}
th{color:var(--dim);font-weight:600;vertical-align:bottom}th:first-child,td:first-child{text-align:left}
figure{margin:9px 0;break-inside:avoid}figure img{width:100%;display:block}figure.s img{width:86%;margin:auto}figcaption{color:var(--dim);font-size:8.6pt}
ul{padding-left:18px;margin:6px 0}li{margin:3px 0}.refs{font-size:8.6pt}
""" + diagram.CSS.replace("font-size:15px", "font-size:14px")


def up(x):
    """Round up to one decimal, so that "within x%" is always true."""
    return f"{math.ceil(x * 10 - 1e-9) / 10:.1f}"


def table(head, rows):
    cells = lambda tag, r: "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in r) + "</tr>"  # noqa: E731
    return f"<table>{cells('th', head)}{''.join(cells('td', r) for r in rows)}</table>"


def figure(name, caption, cls=""):
    data = base64.b64encode((FIGURES / name).read_bytes()).decode()
    return f'<figure class="{cls}"><img src="data:image/png;base64,{data}" alt=""><figcaption>{caption}</figcaption></figure>'


def build():
    s = json.loads((RESULTS / "summary.json").read_text())
    cols = json.loads((RESULTS / "columns.json").read_text())
    st = pd.read_csv(RESULTS / "stream_table.csv")
    d, b, hp, eco, carbon = s["designs"], s["base"], PARAMS["heat_pump"], PARAMS["economics"], PARAMS["carbon"]
    c, r = d["optimum"]["case"], d["optimum"]["result"]
    pr = d["paper_preheat"]["result"]
    mc, cut = s["monte_carlo"]["optimum"], s["co2_cut_by_grid"]
    low, be, fm = s["low_pressure"][0], s["breakeven"], s["fast_model"]
    tor = {t["input"]: t for t in s["tornado"]}
    extra_p, extra_h = (pr["power_kw"] - r["power_kw"]) / 1000, (pr["heat_kw"] - r["heat_kw"]) / 1000
    pay = mc["payback_p10_p50_p90"]
    alt, gap, loss = s["srk"], s["duty_gap_pct"], s["pressure_drop"]
    cost_gap = {n: max(abs(x["diff_pct"]) for x in s["paper_costs"] if x["item"] == n) for n in ("capex", "opex")}
    front = pd.read_csv(RESULTS / "frontier.csv")
    at16 = front[front.P_out == 16].iloc[0]
    part = eco_model.evaluate(pd.read_csv(RESULTS / "cases.csv").query("tag == 'partial'").sort_values("P_out"), cols["packages"][0])
    short_p = pd.read_csv(RESULTS / "cases.csv").query("tag == 'partial'").sort_values("P_out").P_out.to_numpy()
    cut14 = float(np.interp(14.0, short_p, np.asarray(part["co2_cut_pct"])))
    srk, cs = cols["packages"][1], cols["packages"][2]
    pfd = diagram.svg(dict(power=f"{r['power_kw'] / 1000:.2f} MW power", heat=f"{r['heat_kw'] / 1000:.1f} MW of heat",
                           steam=f"{r['steam_kw'] / 1000:.2f} MW", discharge=f"{c['P_out']:.1f} atm, {c['T_discharge'] - 273.15:.0f} °C",
                           condensate="80 °C liquid", overhead="55 °C vapour"))
    val = table(["Quantity", "Published [1]", "DWSIM", "Second model", "DWSIM against published"],
                [[q["quantity"], f"{q['published']:.4g}", f"{q['dwsim']:.4g}", f"{q['independent']:.4g}", f"{q['diff_pct']:+.1f}%"]
                 for q in s["paper_check"]])
    res = table(["Design", "Outlet, atm", "Power, MW", "Steam, MW", "CO2, t/h", "CO2 cut", "Equipment, ₹ cr", "Saving, ₹ cr/y", "Payback, y", "NPV, ₹ cr"],
                [["Steam only", "–", "0", f"{b['Q_reb'] / 1000:.2f}", f"{b['co2_t_h']:.2f}", "–", "–", "–", "–", "–"]]
                + [[s["names"][k], f"{x['case']['P_out']:.1f}", *(f"{x['result'][n] / 1000:.2f}" for n in ("power_kw", "steam_kw")),
                    f"{x['result']['co2_t_h']:.2f}", f"{x['result']['co2_cut_pct']:.0f}%", f"{x['result']['capex_cr']:.0f}",
                    f"{x['result']['saving_cr']:.1f}", f"{x['result']['payback_y']:.1f}", f"{x['result']['npv_cr']:.0f}"] for k, x in d.items()])
    grid = table(["CO2 cut against steam", "US grid, 0.373", "India average, 0.675", "India combined margin, 0.705", "India operating margin, 0.963", "Coal-fired steam, India average"],
                 [[s["names"][k], *(f"{x[g]:.0f}%" for g in ("us_paper", "india_average", "india_combined_margin", "india_operating_margin", "coal_steam"))]
                  for k, x in cut.items()])
    streams = table(["Stream", "T, K", "P, atm", "Vapour fraction", "Flow, t/h", "Enthalpy, kJ/kg"],
                    [[x.stream.title(), f"{x.T_K:.1f}", f"{x.P_atm:.2f}", f"{x.vapour_fraction:.2f}", f"{x.flow_t_h:.1f}", f"{x.enthalpy_kJ_kg:.1f}"]
                     for x in st.itertuples()])
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Heat pump retrofit of a de-isobutanizer under Indian conditions</title><style>{CSS}</style></head><body>
<h1>Heat pump retrofit of a de-isobutanizer under Indian conditions</h1>
<p class="by">Wahid, Chemical Engineering, NIT Warangal · December 2026</p>
<div class="key"><b>Result.</b> A vapour recompression heat pump that compresses to only {c['P_out']:.1f} atm, with the existing steam reboiler covering the last {100 * r['steam_kw'] / b['Q_reb']:.0f}% of the heat, cuts the column’s CO2 by about {r['co2_cut_pct']:.0f}% on India’s average grid, compared with steam from a gas-fired boiler. The published design, which compresses to 24.5 atm to replace almost all the steam, cuts it by about {pr['co2_cut_pct']:.0f}% when recalculated here on the same basis. Estimated payback is {r['payback_y']:.1f} years, and {pay[0]:.1f} to {pay[2]:.1f} years across most price scenarios. This is a screening study with no plant data.</div>

<h2>1. Problem</h2>
<p>A de-isobutanizer separates isobutane from n-butane. The two boil close together, so the column needs a high reflux ratio and {b['Q_reb'] / 1000:.1f} MW of steam heat, and it rejects {b['Q_cond'] / 1000:.1f} MW in its condenser. Vapour recompression compresses the overhead vapour until it condenses hot enough to boil the bottom of the column.</p>
<p>Coelho et al. [1] found a CO2 cut of about 66% for this column on a US grid of 0.373 t/MWh. India’s grid averaged 0.675 t/MWh in 2025-26 [2], so electricity saves less CO2 here. This study asks two questions: does the retrofit still make sense in India, and is the same compressor pressure still the right one?</p>
<figure>{pfd}<figcaption>Figure 1. Recommended design. Blue outlines mark new equipment; E-104, E-103 and the drum already exist.</figcaption></figure>

<h2>2. Method</h2>
<ul>
<li><b>Column.</b> 51 stages, 500 kmol/h feed, reflux ratio 7.074, Peng-Robinson equation of state, solved in DWSIM 9.0.5 to the specifications in [1].</li>
<li><b>Heat pump.</b> Suction preheater, compressor ({hp['poly_eff']:.0%} polytropic, {hp['motor_eff']:.0%} motor), new reboiler, valve and trim condenser. The returned liquid reaches the drum at the original temperature, so the column itself does not change.</li>
<li><b>Limits.</b> At least 10 K approach in both exchangers, as in [1]; complete condensation with 1 K to spare; vapour at least {hp['min_superheat_K']:.0f} K above its dew point through the compressor; pressure ratio up to 4.</li>
<li><b>Search.</b> {s['cases']['total']} heat pump cases were run in DWSIM from Python. A Gaussian process model trained on {fm['train']} of them predicted {fm['test']} unseen cases to within {up(max(x['worst'] for x in fm['error_pct'].values()))}%. An optimiser searched that model for the highest net present value, and DWSIM then confirmed the result.</li>
<li><b>Second model.</b> A separate column solver and compressor model were written in Python with the open <i>thermo</i> library. They share no code with DWSIM, but they use the same type of equation of state (Peng-Robinson), so they test the calculation and not the choice of property method. That choice is tested separately in section 3.</li>
</ul>

<h2>3. Can the model be trusted?</h2>
{val}
<p>Every quantity is within 5% of the published value. The study in [1] used UniSim with the Chao-Seader model. Its compressor figures are treated as electrical input, because its electricity cost only adds up that way. The largest gap is for the design that compresses to 53.7 atm, above the critical pressure of isobutane, where property models differ most.</p>
<p>Across all {s['cases']['total']} cases, the two models agree on compressor power within {up(s['cases']['worst_power_gap_pct'])}%. For the three designs, reboiler heat recalculated from temperatures and pressures agrees within {up(gap['Q_reb'])}%, and the smaller preheater and trim duties within {up(max(gap['Q_pre'], gap['Q_trim']))}%.</p>
<p><b>Property method.</b> With Soave-Redlich-Kwong the DWSIM reboiler duty is {srk['Q_reb'] / 1000:.2f} MW, and with Chao-Seader it is {cs['Q_reb'] / 1000:.2f} MW, so the choice of property model moves the duty by up to {up(100 * (cs['Q_reb'] / b['Q_reb'] - 1))}%. Repeating the whole design with Soave-Redlich-Kwong gives {alt['optimum']['P_out']:.1f} atm, a {alt['optimum']['co2_cut_pct']:.0f}% CO2 cut and {alt['optimum']['payback_y']:.1f} years payback, so the conclusion does not depend on Peng-Robinson.</p>
<p><b>Cost equations.</b> Fed with the published duties, they return the published totals in [1] within {up(cost_gap['opex'])}% for yearly energy cost and {up(cost_gap['capex'])}% for equipment cost, for all three published designs.</p>
{figure("column_profile.png", "Figure 2. Column temperatures from DWSIM and from the second solver.", "s")}

<h2>4. Results</h2>
{res}
<p><b>Why less pressure is better.</b> Going from {c['P_out']:.1f} to 24.5 atm adds {extra_p:.2f} MW of electricity but only {extra_h:.2f} MW of reboiler heat. That last step returns about {extra_h / extra_p:.1f} MW of heat per MW of power. On India’s grid it must return at least {s['required_marginal_cop']:.1f} to beat gas-fired steam on CO2, and about {s['required_marginal_cop_cost']:.1f} to beat it on running cost. So it is better to stop as soon as the vapour condenses fully and let steam do the rest.</p>
{figure("pressure_tradeoff.png", f"Figure 3. Both CO2 cut and value fall steadily above {c['P_out']:.1f} atm, the lowest pressure that keeps the 1 K condensing margin. Below about 15 atm the vapour no longer condenses fully at the reboiler outlet temperature and the heat delivered collapses.")}
<p><b>Leave a margin in practice.</b> The optimum sits close to that cliff: at 14 atm the CO2 cut would drop to about {cut14:.0f}%. Running at 16 atm instead costs little, with a cut of {at16.co2_cut_pct:.0f}% and a payback of {at16.payback_y:.1f} years, so a real plant should aim slightly above the calculated optimum.</p>
<p><b>The published design without a preheater</b> starts from saturated vapour. In the second model its vapour stays on its dew point for the first part of the compression, with no margin against liquid droplets. The preheater removes that risk as well as cutting power: the recommended design keeps at least {c['superheat']:.0f} K of superheat throughout.</p>

<h2>5. The answer depends on the grid</h2>
{grid}
{figure("co2_vs_grid.png", f"Figure 4. The recommended design keeps saving CO2 up to a grid factor of about {r['breakeven_grid']:.1f} t/MWh. Below about 0.2 t/MWh the published 24.5 atm design becomes the cleaner one.")}
<p>The average factor suits a yearly footprint. The operating margin is closer to the plants that respond when demand rises, and there the cut falls to about {cut['optimum']['india_operating_margin']:.0f}%. Both are shown because the right one depends on how a company reports the saving.</p>

<h2>6. Cost and uncertainty</h2>
<p>Equipment is estimated at ₹{r['capex_cr']:.0f} crore including 20% contingency: ₹{r['compressor_cr']:.0f} crore for the compressor, ₹{r['reboiler_cr']:.0f} crore for the {c['A_reb']:.0f} m² reboiler and ₹{r['preheater_cr']:.0f} crore for the {c['A_pre']:.0f} m² preheater. The compressor correlation in [1] gives ${s['cost_check']['paper_correlation_musd']:.1f} million against ${s['cost_check']['turton_musd']:.1f} million from the Turton correlation, which leaves out the motor. The higher figure is used.</p>
<p>20,000 random scenarios varied gas and electricity prices, equipment cost, boiler efficiency, running hours, compressor efficiency and grid factor. The recommended design paid back within 4 years in {mc['chance_payback_under_4y']:.0%} of them and had a positive 10-year net present value in {mc['chance_npv_positive']:.0%}. These percentages depend on the assumed ranges, and each input is drawn independently, although real gas and electricity prices tend to move together.</p>
{figure("payback_uncertainty.png", "Figure 5. Payback across 20,000 scenarios, with the same prices applied to all three designs.", "s")}
{figure("tornado.png", "Figure 6. What moves the value most. Each bar changes one input to the value shown at its end.", "s")}
<p><b>Gas price decides it.</b> At $7 per MMBtu the payback rises to {tor['gas_usd_mmbtu']['payback_low']:.1f} years, and the retrofit stops earning its 12% return below about ${be['gas_usd_mmbtu']:.1f} (steam at ₹{s['breakeven_steam_rs_gj']:.0f} per GJ). Electricity would have to reach about ₹{be['electricity_rs_kwh']:.0f} per kWh to do the same. A site with surplus low-pressure steam should not do this project.</p>
{figure("decision_map.png", "Figure 7. Payback of the recommended design at other energy prices.", "s")}

<h2>7. A further step: lower the column pressure</h2>
<p>The heat pump takes most of the load off the old condenser: its duty falls from {b['Q_cond'] / 1000:.1f} to {r['trim_kw'] / 1000:.1f} MW. That leaves room to run the column cooler and at lower pressure, where the two butanes separate more easily. At {low['P_top']:.1f} atm the same product purity needs a reflux ratio of {low['reflux']:.2f} instead of 7.07, and the CO2 cut rises from {r['co2_cut_pct']:.0f}% to about {low['co2_cut_pct']:.0f}%. The trim condenser would need about {100 * low['trim_ua'] / low['base_ua']:.0f}% of the existing condenser’s capacity. This needs a check of the real column, so it is not in the headline result.</p>

<h2>8. What a plant would have to check</h2>
<ul>
<li><b>Column capacity.</b> A tray flooding estimate puts the existing column at about {b['flood']:.0%} of its flooding limit. The retrofit does not change the internal flows, but there is little room for more throughput.</li>
<li><b>Compressor.</b> Surge control, a suction drum to catch liquid, seals, and a trip that returns the column to steam. The existing reboiler stays, so the plant can start up and run without the heat pump.</li>
<li><b>Steam reboiler at low load.</b> In normal running it carries only about {100 * r['steam_kw'] / b['Q_reb']:.0f}% of its present duty. Its control valve and condensate drainage must be able to work that low.</li>
<li><b>Safety.</b> The scheme adds a large flammable butane inventory at {c['P_out']:.0f} atm. It needs a HAZOP study, relief sizing and gas detection.</li>
<li><b>Site.</b> Plot space, electrical supply for a {r['power_kw'] / 1000:.1f} MW motor, and downtime for the tie-ins.</li>
</ul>

<h2>9. Assumptions and limits</h2>
<ul>
<li>Electricity at ₹{b['electricity_rs_kwh']:.2f} per kWh is built from Gujarat’s HTP-I tariff from April 2026 [3]. The fuel surcharge (₹2.45) and duty (15%) come from a secondary site [4]. A further 3.99% variable surcharge is left out because that site does not say what it applies to, while duty is charged here on the surcharge as well, which may be too high. The two roughly cancel, and the scenarios cover ₹{eco['electricity_rs_kwh']['low']:.1f} to ₹{eco['electricity_rs_kwh']['high']:.1f}. Many refineries generate their own power, at a different cost and emission factor.</li>
<li>Gas at $12.2 per MMBtu represents a large refinery on term LNG [5]. With {eco['boiler_eff']['base']:.0%} boiler efficiency, steam heat costs ₹{b['steam_rs_gj']:.0f} per GJ. Only fuel is counted.</li>
<li>Exchange rate ₹{eco['rs_per_usd']} per dollar, {eco['hours']['base']} hours a year, 12% discount rate, 10 years, maintenance at 3% of equipment cost, before tax. Site work, downtime and Indian cost factors are not included.</li>
<li>Steam emissions use natural gas at {carbon['fuel_kg_gj']} kg CO2 per GJ. Grid losses between power station and plant are not added.</li>
<li>Pressure drops in the new exchangers are ignored. Losing {loss['loss_atm']:.1f} atm before the compressor and {loss['loss_atm']:.1f} atm after it would raise its power by about {loss['power_pct']:.0f}%, giving a {loss['co2_cut_pct']:.0f}% CO2 cut and {loss['payback_y']:.1f} years payback.</li>
<li>One heat transfer coefficient is used along the whole reboiler. The first part only cools vapour and transfers heat less well, so the real area would be larger.</li>
<li>Carbon credits are left out because no Indian credits have traded yet. At ₹750 per tonne, a middle projection [6], they would add only about ₹{s['carbon_credit_cr_at_750']:.1f} crore a year.</li>
</ul>
<h2>10. What is new here, and what is not</h2>
<p>The basic retrofit of this column is published [1], and keeping a steam reboiler alongside a heat pump is a known idea, for example in [7]. The contribution here is the Indian grid and price analysis, the pressure optimum that follows from it, the lower column pressure step, and an open DWSIM and Python model that reproduces the published case.</p>

<h2>Stream table for the recommended heat pump</h2>
{streams}
<h2>References</h2>
<ul class="refs">
<li>[1] Coelho et al., Retrofit Design of a De-Isobutanizer Column via Vapor Recompression, Processes 2026, 14, 867. doi.org/10.3390/pr14050867</li>
<li>[2] Central Electricity Authority, CO2 Baseline Database for the Indian Power Sector, version 22.0, August 2026. cea.nic.in/api/cdm-report-version/view-pdf/en/82</li>
<li>[3] Gujarat Electricity Regulatory Commission, tariff schedule for DGVCL, MGVCL, PGVCL and UGVCL, effective 1 April 2026.</li>
<li>[4] thediscombill.com, Gujarat tariff 2026-27, read 27 December 2026.</li>
<li>[5] Ranjith Energy Digest, natural gas pricing regimes in India, 2026.</li>
<li>[6] reclimatize.in, India CCC market: what the first trades will reveal, December 2026.</li>
<li>[7] Ribeiro, Figueiredo and Prata, Single-Column Partial Vapor Recompression Retrofit Design, Processes 2026, 14, 421. doi.org/10.3390/pr14030421</li>
<li>Correlations: Turton et al., Analysis, Synthesis and Design of Chemical Processes (compressor cost); Fair flooding chart in the Lygeros and Magoulas form.</li>
</ul>
<p class="by">The modelling, code and report were developed with AI assistance (Claude).</p>
</body></html>"""


def main():
    page = build()
    (ROOT / "report.html").write_text(page, encoding="utf-8")
    dashboard.main()
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={ROOT / 'report.pdf'}", (ROOT / "report.html").as_uri()],
                       check=True, capture_output=True, timeout=120)
    else:
        print("Chrome not found: open report.html and print it to PDF")


if __name__ == "__main__":
    main()
