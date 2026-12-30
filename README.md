# Heat pump retrofit of a de-isobutanizer under Indian conditions

A refinery column that separates isobutane from n-butane uses 10.5 MW of steam. This project finds the heat pump design that cuts its cost and CO2 the most on India's grid, and shows when it stops being worthwhile.

**[Open the live dashboard](https://abdul-wahid2008.github.io/deisobutanizer-heat-pump-retrofit/dashboard.html)**

**Result:** compressing the overhead vapour to only 15.4 atm, and keeping a little steam, cuts CO2 by about 55% against gas-fired steam, with an estimated 2.3-year payback. A published design at 24.5 atm cuts it by about 38% when recalculated under the same conditions.

![CO2 cut against grid emission factor for the three designs](figures/co2_vs_grid.png)

| Open this | What it is |
| --- | --- |
| [`report.pdf`](report.pdf) | The full report: method, checks, results, limits |
| [Live dashboard](https://abdul-wahid2008.github.io/deisobutanizer-heat-pump-retrofit/dashboard.html) | Interactive page: move prices, pressure and grid emissions (file: [`dashboard.html`](dashboard.html)) |
| [`model/deisobutanizer_heat_pump.dwxmz`](model/deisobutanizer_heat_pump.dwxmz) | DWSIM file with the column and the recommended heat pump |
| [`params.yaml`](params.yaml) | Every assumption, with its source and range |

## How it was checked

- Every validated quantity is within 5% of the published study (Coelho et al., Processes 2026, 14, 867).
- A second column solver and compressor model, written without DWSIM, agree within 0.4% on column duties and 1.3% on compressor power across all 556 cases. It uses the same type of equation of state (Peng-Robinson), so it tests the calculation, not the property method.
- Repeating the design with Soave-Redlich-Kwong gives a 54% cut and the same 2.3-year payback.
- The cost equations return the published study's own totals within 0.2% for energy and 2.1% for equipment.
- 28 automated tests cover material and energy balances, hand-calculated costs, design limits, the DWSIM file and the dashboard's equations.

## Run it

```
pip install -r requirements.txt
python -m pytest                 # tests; the DWSIM ones skip themselves if DWSIM is missing
python -m hpretrofit analyse     # after changing params.yaml: costs, CO2, charts, report, dashboard
python -m hpretrofit all         # everything, including about 4 minutes of DWSIM runs
```

`all` needs [DWSIM 9](https://dwsim.org). Set `DWSIM_DIR` to its folder if it is not found automatically. If you change `column` or `heat_pump` in `params.yaml`, run `all`, because the saved simulations no longer apply. The PDF is printed with Chrome; without it, open `report.html` and print.

| Code | Job |
| --- | --- |
| `dwsim_engine.py` | Builds and solves the column and heat pump in DWSIM |
| `independent.py` | Second model without DWSIM, plus exchanger areas and tray flooding |
| `simulate.py` | Runs all cases in parallel and rejects any where the two models disagree |
| `optimise.py` | Fast model, search, and the design confirmed in DWSIM |
| `economics.py`, `analyse.py` | Cost, CO2, break-even points and 20,000 random scenarios |
| `figures.py`, `report.py`, `dashboard.py`, `diagram.py` | Outputs |

Built on Linux with DWSIM 9.0.5 and Python 3.13. This is a screening study with no plant data. The modelling, code and report were developed with AI assistance (Claude).
