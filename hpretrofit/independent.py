"""A second model that never touches DWSIM. It uses the open-source `thermo` library.

It re-solves the whole column (Wang-Henke bubble-point method with energy balances) and the compressor,
and it supplies exchanger areas, dew-point margins and tray flooding.
"""
import math
from functools import lru_cache

import numpy as np
from scipy.interpolate import CubicSpline
from thermo import PRMIX, SRKMIX, CEOSGas, CEOSLiquid, ChemicalConstantsPackage, FlashVL
from thermo.interaction_parameters import IPDB

from .config import ATM, PARAMS

COL, HP = PARAMS["column"], PARAMS["heat_pump"]
_c, _p = ChemicalConstantsPackage.from_IDs(["isobutane", "butane", "ethane"])
_kij = IPDB.get_ip_asymmetric_matrix("ChemSep PR", _c.CASs, "kij")
_kw = dict(eos_kwargs=dict(Tcs=_c.Tcs, Pcs=_c.Pcs, omegas=_c.omegas, kijs=_kij),
           HeatCapacityGases=_p.HeatCapacityGases)
flasher = FlashVL(_c, _p, liquid=CEOSLiquid(PRMIX, **_kw), gas=CEOSGas(PRMIX, **_kw))
MW = np.array(_c.MWs)
_srk = dict(eos_kwargs=dict(Tcs=_c.Tcs, Pcs=_c.Pcs, omegas=_c.omegas), HeatCapacityGases=_p.HeatCapacityGases)
flasher_srk = FlashVL(_c, _p, liquid=CEOSLiquid(SRKMIX, **_srk), gas=CEOSGas(SRKMIX, **_srk))   # property check only


# ---------------------------------------------------------------- compressor and exchangers
@lru_cache(maxsize=16)
def _dew_curve(z):
    """Dew temperature against pressure (Pa), tabulated once per composition. Good to about 0.001 K."""
    p = np.geomspace(5, 33, 30) * ATM
    return CubicSpline(p, [flasher.flash(VF=1, P=x, zs=list(z)).T for x in p])


def compressor(z, mol_s, p_in, p_out, t_in=None, eff=HP["poly_eff"], steps=25):
    """Shaft power (kW), discharge T (K) and smallest superheat (K) from many small isentropic steps."""
    s = flasher.flash(T=t_in, P=p_in * ATM, zs=z) if t_in else flasher.flash(VF=1, P=p_in * ATM, zs=z)
    h0, margin, dew = s.H(), math.inf, _dew_curve(tuple(z))
    for p in np.geomspace(p_in * ATM, p_out * ATM, steps + 1):
        if p > p_in * ATM * 1.0001:
            ideal = flasher.flash(S=s.S(), P=p, zs=z)
            s = flasher.flash(H=s.H() + (ideal.H() - s.H()) / eff, P=p, zs=z)
        if p < 32 * ATM:                                 # dew point only exists below the critical region
            margin = min(margin, s.T - float(dew(p)))
    return mol_s * (s.H() - h0) / 1000, s.T, margin


def bubble_T(z, p_atm):
    return flasher.flash(VF=0, P=p_atm * ATM, zs=z).T


def bubble_P(z, T, model=flasher):
    return model.flash(VF=0, T=T, zs=z).P / ATM


def reboiler_area(z, q_kw, p_out, t_discharge, t_boil, t_hot_out, u=HP["U_reboiler"], n=41):
    """Area (m2) from the hot-side cooling curve against liquid boiling at t_boil, and the smallest gap (K)."""
    hot = flasher.flash(T=t_discharge, P=p_out * ATM, zs=z).H()
    cold = flasher.flash(T=t_hot_out, P=p_out * ATM, zs=z).H()
    gap = np.array([flasher.flash(H=h, P=p_out * ATM, zs=z).T for h in np.linspace(hot, cold, n)]) - t_boil
    if gap.min() <= 0:
        return math.inf, gap.min()
    return q_kw * np.trapezoid(1 / gap, dx=1 / (n - 1)) / u, gap.min()


def preheater_area(q_kw, t_cold_in, t_cold_out, t_hot_in, t_hot_out, u=HP["U_preheater"]):
    d1, d2 = t_hot_in - t_cold_out, t_hot_out - t_cold_in
    if min(d1, d2) <= 0:
        return math.inf, min(d1, d2)
    lmtd = d1 if abs(d1 - d2) < 1e-6 else (d1 - d2) / math.log(d1 / d2)
    return q_kw / (u * lmtd), min(d1, d2)


def loop_duties(z, mol_s, p_in, case):
    """Heat duties (kW) of one DWSIM case, recomputed here from its temperatures and pressures alone."""
    p_out, t_suc = case["P_out"], case["T_suction"]
    preheated = t_suc is not None and case["Q_pre"] > 1
    w, _, _ = compressor(z, mol_s, p_in, p_out, t_suc if preheated else None)
    over = flasher.flash(VF=1, P=p_in * ATM, zs=z).H()
    suction = flasher.flash(T=t_suc, P=p_in * ATM, zs=z).H() if preheated else over
    hot_out = flasher.flash(T=case["T_hot_out"], P=p_out * ATM, zs=z).H()
    drum = flasher.flash(VF=0, P=p_in * ATM, zs=z).H()
    pre = mol_s * (suction - over) / 1000
    return dict(W=w, Q_reb=mol_s * (suction - hot_out) / 1000 + w, Q_pre=pre, Q_trim=mol_s * (hot_out - drum) / 1000 - pre)


# ---------------------------------------------------------------- column
def solve_column(reflux=COL["reflux"], tol=1e-5, max_iter=200):
    """51-stage column with a total condenser, solved stage by stage without DWSIM."""
    n, nf = COL["stages"], COL["feed_stage"] - 1
    z = np.array(list(COL["feed_z"].values()))
    f, d = COL["feed_kmol_h"] / 3.6, COL["distillate_kmol_h"] / 3.6
    b = f - d
    p = np.linspace(COL["P_top_atm"], COL["P_bottom_atm"], n) * ATM
    feed = flasher.flash(T=COL["feed_T_K"], P=COL["feed_P_atm"] * ATM, zs=list(z))
    hf = feed.H()
    t = np.linspace(321, 343, n)
    v = np.full(n, d * (reflux + 1))
    v[0] = 0.0
    k = np.array([[1.15, 0.85, 3.5]] * n)
    qc = qr = 0.0
    for it in range(1, max_iter + 1):
        fcum = np.where(np.arange(n) >= nf, f, 0.0)
        lq = np.empty(n)                                 # liquid leaving each stage
        for j in range(n - 1):
            lq[j] = v[j + 1] + fcum[j] - d
        lq[-1] = b
        x = np.empty((n, 3))
        for i in range(3):                               # component balances, tridiagonal
            a = np.zeros((n, n))
            rhs = np.zeros(n)
            rhs[nf] = -f * z[i]
            for j in range(n):
                a[j, j] = -(lq[j] + (d if j == 0 else v[j] * k[j, i]))
                if j:
                    a[j, j - 1] = lq[j - 1]
                if j < n - 1:
                    a[j, j + 1] = v[j + 1] * k[j + 1, i]
            x[:, i] = np.linalg.solve(a, rhs)
        x = np.clip(x, 1e-12, None)
        x /= x.sum(axis=1, keepdims=True)
        t_new, hl, hv = np.empty(n), np.empty(n), np.empty(n)
        for j in range(n):
            s = flasher.flash(VF=0, P=p[j], zs=list(x[j]))
            y = np.array(s.gas.zs)
            t_new[j], k[j], hl[j], hv[j] = s.T, y / x[j], s.liquid0.H(), s.gas.H()
        # energy balances from the top down give the vapour flows
        v_new = v.copy()
        v_new[1] = d * (reflux + 1)
        qc = v_new[1] * (hv[1] - hl[0])
        for j in range(1, n - 1):                        # envelope: condenser down to stage j
            fj = f if j >= nf else 0.0
            v_new[j + 1] = (d * hl[0] + qc - fj * hf - (d - fj) * hl[j]) / (hv[j + 1] - hl[j])
        qr = d * hl[0] + b * hl[-1] + qc - f * hf
        err = np.abs(t_new - t).max() + np.abs(v_new - v).max() / v.max()
        t, v = t_new, v + 0.8 * (v_new - v)
        if err < tol and it > 3:
            break
    else:
        raise RuntimeError(f"independent column did not converge, error {err:.2e}")
    return dict(Q_reb=qr / 1000, Q_cond=qc / 1000, T_drum=t[0], T_bottom=t[-1], x_dist=list(x[0]),
                x_bott=list(x[-1]), iterations=it, T=list(t))


# ---------------------------------------------------------------- tray flooding
def flooding(column, active=0.88):
    """Approach to jet flooding on every tray: Fair chart, Lygeros-Magoulas fit, 24 in spacing."""
    area = math.pi / 4 * COL["diameter_m"] ** 2 * active
    out = []
    for j in range(1, COL["stages"] - 1):
        T, P, x, y = column["T"][j], column["P"][j], column["x"][j], column["y"][j]
        mv, ml = float(MW @ y) / 1000, float(MW @ x) / 1000
        gas = flasher.flash(VF=1, P=P, zs=list(y))
        rho_v = mv / gas.V()
        vl = [_p.VolumeLiquids[i](T, P) for i in (0, 1)]
        w = np.array([x[0] + x[2], x[1]])                # trace ethane counted as isobutane
        rho_l = ml / float(w @ vl)
        sigma = float(w @ [_p.SurfaceTensions[i](T) for i in (0, 1)]) * 1000
        flv = column["L"][j] * ml / (column["V"][j] * mv) * math.sqrt(rho_v / rho_l)
        csb = 0.0105 + 8.127e-4 * COL["tray_spacing_mm"] ** 0.755 * math.exp(-1.463 * flv ** 0.842)
        u_flood = csb * (sigma / 20) ** 0.2 * math.sqrt((rho_l - rho_v) / rho_v)
        out.append(column["V"][j] * mv / rho_v / area / u_flood)
    return max(out), 1 + 1 + int(np.argmax(out))
