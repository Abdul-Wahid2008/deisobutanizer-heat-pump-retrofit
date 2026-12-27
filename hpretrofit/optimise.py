"""Fast model of the DWSIM cases (Gaussian process), a search over it, and a DWSIM run that confirms the result."""
import warnings

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.optimize import differential_evolution
from sklearn.exceptions import ConvergenceWarning
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import RBF, ConstantKernel, WhiteKernel
from sklearn.model_selection import train_test_split

from . import independent as ind
from .config import PARAMS
from .economics import evaluate

HP = PARAMS["heat_pump"]
INPUTS = ["P_out", "T_suction", "T_hot_out"]
OUTPUTS = {"W": False, "Q_reb": False, "T_discharge": False, "A_reb": True, "A_pre": True}   # True: fit the logarithm


class FastModel:
    def __init__(self, cases):
        train, test = train_test_split(cases, test_size=0.2, random_state=0)
        self.lo, self.hi = train[INPUTS].min().to_numpy(), train[INPUTS].max().to_numpy()
        x = self._scale(train[INPUTS].to_numpy())
        self.gp, self.error_pct = {}, {}
        for name, log in OUTPUTS.items():
            y = np.log(train[name]) if log else train[name]
            kernel = ConstantKernel(10, (1e-2, 1e6)) * RBF([1.0] * 3, (0.05, 100)) + WhiteKernel(1e-6, (1e-10, 1e-2))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", ConvergenceWarning)   # length scales may rest on a bound
                self.gp[name] = GaussianProcessRegressor(kernel, normalize_y=True).fit(x, y)
            rel = np.abs(self.predict(test[INPUTS].to_numpy(), [name])[name] / test[name].to_numpy() - 1) * 100
            self.error_pct[name] = dict(mean=float(rel.mean()), worst=float(rel.max()))
        self.n_train, self.n_test = len(train), len(test)

    def _scale(self, x):
        return (np.atleast_2d(x) - self.lo) / (self.hi - self.lo)

    def predict(self, x, names=tuple(OUTPUTS)):
        x = self._scale(x)
        out = {n: self.gp[n].predict(x) for n in names}
        return {n: np.exp(v) if OUTPUTS[n] else v for n, v in out.items()}


def optimise(model, column, objective="npv_cr", min_approach=HP["min_approach_K"], **changes):
    """Search the fast model for the best design inside every limit in params.yaml."""
    z, t_boil = column["x_dist"], column["T_bottom"]
    p = np.linspace(12, 32, 21)
    bubble = CubicSpline(p, [ind.bubble_T(z, x) for x in p])

    def score(x):
        x = x.T
        r = {**model.predict(x), "P_out": x[:, 0]}
        value = -evaluate(r, column, **changes)[objective]
        limits = [bubble(x[:, 0]) - x[:, 2] - HP["min_condensing_margin_K"], x[:, 2] - t_boil - min_approach,
                  x[:, 2] - x[:, 1] - min_approach, HP["max_discharge_K"] - r["T_discharge"],
                  HP["max_pressure_ratio"] * PARAMS["column"]["P_top_atm"] - x[:, 0]]
        return value + 100 * sum(np.maximum(0, -g) for g in limits)

    res = differential_evolution(score, list(zip(model.lo, model.hi, strict=False)), seed=1, vectorized=True, updating="deferred",
                                 popsize=20, maxiter=150, tol=1e-7, polish=False)
    return dict(zip(INPUTS, map(float, res.x), strict=False))
