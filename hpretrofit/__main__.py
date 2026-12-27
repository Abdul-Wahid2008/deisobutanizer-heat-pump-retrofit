"""python -m hpretrofit [columns|cases|optimise|analyse|report|all]"""
import json
import sys

import pandas as pd

from .config import FIGURES, MODEL, RESULTS


def optimise():
    from . import optimise as opt
    from . import simulate as sim
    cols = json.loads((RESULTS / "columns.json").read_text())
    base, cases = cols["packages"][0], pd.read_csv(RESULTS / "cases.csv")
    fast = opt.FastModel(cases[cases.ok & (cases.tag == "sample")])
    best = opt.optimise(fast, base)
    jobs = sim.jobs_for(base, [("optimum", best["P_out"], best["T_suction"], best["T_hot_out"])])
    confirmed = sim.run_case(jobs[0])
    guess = {k: float(x[0]) for k, x in fast.predict([[best[n] for n in opt.INPUTS]]).items()}
    alternatives = dict(best_co2=opt.optimise(fast, base, "co2_cut_pct"), best_npv_5K=opt.optimise(fast, base, min_approach=5.0))
    out = dict(confirmed=confirmed, fast_model=dict(train=fast.n_train, test=fast.n_test, error_pct=fast.error_pct,
               prediction_at_optimum=guess, confirm_gap_pct={k: 100 * (guess[k] / confirmed[k] - 1) for k in guess}),
               alternatives=alternatives)
    sim.write_json("optimum.json", out)
    sim.build_file(confirmed, base)


def main(step="all"):
    for d in (RESULTS, FIGURES, MODEL):
        d.mkdir(exist_ok=True)
    from . import analyse
    if step in ("columns", "all"):
        from . import simulate
        simulate.run_columns()
    if step in ("cases", "all"):
        from . import simulate
        simulate.run_cases()
        simulate.run_srk()
    if step in ("optimise", "all"):
        optimise()
    if step in ("analyse", "all"):
        analyse.main()
    if step in ("analyse", "report", "all"):
        from . import figures, report
        figures.main()
        report.main()


if __name__ == "__main__":
    main(*sys.argv[1:])
