"""The column and the heat pump, built and solved in DWSIM from Python.

DWSIM is found through the DWSIM_DIR environment variable or the usual install folders.
Run on Linux with DWSIM 9.0.5 and .NET 8.
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

from .config import ATM, PARAMS

COL, HP = PARAMS["column"], PARAMS["heat_pump"]


def find_dwsim():
    local = os.environ.get("LOCALAPPDATA", "")
    places = [os.environ.get("DWSIM_DIR"), "/usr/local/lib/dwsim", local and os.path.join(local, "DWSIM"),
              r"C:\Program Files\DWSIM", r"C:\Program Files\DWSIM9"]
    for place in filter(None, places):
        if (Path(place) / "DWSIM.Automation.dll").exists():
            return str(Path(place).resolve())
    raise FileNotFoundError("DWSIM not found. Set DWSIM_DIR to the folder that holds DWSIM.Automation.dll.")


DWSIM_DIR = find_dwsim()


@contextmanager
def _in_dwsim_dir():
    """DWSIM loads its data files relative to the working folder."""
    here = os.getcwd()
    os.chdir(DWSIM_DIR)
    try:
        yield
    finally:
        os.chdir(here)


if os.name != "nt":
    from pythonnet import load

    load("coreclr")
import clr  # noqa: E402

sys.path.append(DWSIM_DIR)
from System import AppDomain, Array, Double, ResolveEventHandler  # noqa: E402
from System.Reflection import Assembly  # noqa: E402


def _resolve(_sender, args):
    path = os.path.join(DWSIM_DIR, args.Name.split(",")[0] + ".dll")
    return Assembly.LoadFrom(path) if os.path.exists(path) else None


AppDomain.CurrentDomain.AssemblyResolve += ResolveEventHandler(_resolve)
with _in_dwsim_dir():
    for _dll in ("DWSIM.UnitOperations", "DWSIM.Automation", "DWSIM.Interfaces"):
        clr.AddReference(os.path.join(DWSIM_DIR, _dll + ".dll"))
    from DWSIM.Automation import Automation3
    from DWSIM.Interfaces.Enums.GraphicObjects import ObjectType as OT
    from DWSIM.UnitOperations.UnitOperations import Compressor, Cooler, Heater, Valve

    _sim = Automation3()

PACKAGES = {"PR": "Peng-Robinson (PR)", "SRK": "Soave-Redlich-Kwong (SRK)", "CS": "Chao-Seader"}


def new_flowsheet(package="PR"):
    fs = _sim.CreateFlowsheet()
    for name in COL["feed_z"]:
        fs.AddCompound(name)
    fs.CreateAndAddPropertyPackage(PACKAGES[package])
    return fs


def _solve(fs):
    with _in_dwsim_dir():
        errors = _sim.CalculateFlowsheet4(fs)
    if errors:
        raise RuntimeError("; ".join(e.Message for e in errors))


def save(fs, path):
    _sim.SaveFlowsheet(fs, os.path.abspath(path), True)


def load_file(path):
    with _in_dwsim_dir():
        return _sim.LoadFlowsheet(os.path.abspath(path))


def _adder(fs):
    return lambda kind, x, y, name: fs.AddObject(kind, x, y, name).GetAsObject()


class Column:
    """Steam-heated base case with a total condenser."""

    def __init__(self, fs, reflux=None, p_top=None, distillate=None):
        add = _adder(fs)
        self.fs = fs
        reflux = COL["reflux"] if reflux is None else reflux
        p_top = COL["P_top_atm"] if p_top is None else p_top
        distillate = COL["distillate_kmol_h"] if distillate is None else distillate
        drop = COL["P_bottom_atm"] - COL["P_top_atm"]
        self.feed = add(OT.MaterialStream, 50, 200, "FEED")
        self.dist = add(OT.MaterialStream, 400, 100, "DISTILLATE")
        self.bott = add(OT.MaterialStream, 400, 320, "BOTTOMS")
        qc, qr = add(OT.EnergyStream, 400, 50, "Q-COND"), add(OT.EnergyStream, 400, 380, "Q-REB")
        self.col = col = add(OT.DistillationColumn, 200, 200, "T-101")
        self.feed.SetOverallComposition(Array[Double](list(COL["feed_z"].values())))
        self.feed.SetTemperature(COL["feed_T_K"])
        self.feed.SetPressure(max(COL["feed_P_atm"], p_top + drop) * ATM)
        self.feed.SetMolarFlow(COL["feed_kmol_h"] / 3.6)
        col.SetNumberOfStages(COL["stages"])
        col.ConnectFeed(self.feed, COL["feed_stage"] - 1)
        col.ConnectDistillate(self.dist)
        col.ConnectBottoms(self.bott)
        col.ConnectCondenserDuty(qc)
        col.ConnectReboilerDuty(qr)
        col.SetCondenserSpec("Reflux Ratio", reflux, "", "")
        col.SetReboilerSpec("Product Molar Flow Rate", (COL["feed_kmol_h"] - distillate) / 3.6, "mol/s", "")
        col.SetTopPressure(p_top * ATM)
        n = col.Stages.Count
        for i in range(n):
            col.Stages[i].P = (p_top + drop * i / (n - 1)) * ATM
        col.ColumnPressureDrop = drop * ATM

    def solve(self):
        _solve(self.fs)
        col = self.col
        return dict(
            Q_reb=abs(col.ReboilerDuty), Q_cond=abs(col.CondenserDuty),
            T_drum=self.dist.GetTemperature(), T_bottom=self.bott.GetTemperature(),
            x_dist=list(self.dist.GetOverallComposition()), x_bott=list(self.bott.GetOverallComposition()),
            T=list(col.Tf), P=[s.P for s in col.Stages], L=list(col.Lf), V=list(col.Vf),
            x=[list(r) for r in col.xf], y=[list(r) for r in col.yf])


class HeatPump:
    """Overhead vapour, preheater, compressor, reboiler, preheater, valve, trim condenser, reflux drum."""

    STREAMS = ("OVERHEAD", "SUCTION", "DISCHARGE", "CONDENSATE", "SUBCOOLED", "FLASHED", "TO-DRUM")

    def __init__(self, fs, composition, flow_mol_s, poly_eff=HP["poly_eff"], p_top=None, y0=200):
        add = _adder(fs)
        p_top = COL["P_top_atm"] if p_top is None else p_top
        self.fs = fs
        self.s = [add(OT.MaterialStream, 550 + 140 * i, y0, n) for i, n in enumerate(self.STREAMS)]
        self.pre_cold = add(OT.Heater, 620, y0, "E-101 cold side")
        self.comp = add(OT.Compressor, 760, y0, "K-101")
        self.reb = add(OT.Cooler, 900, y0, "E-102 reboiler hot side")
        self.pre_hot = add(OT.Cooler, 1040, y0, "E-101 hot side")
        self.valve = add(OT.Valve, 1180, y0, "V-101")
        self.trim = add(OT.Cooler, 1320, y0, "E-103 trim condenser")
        units = (self.pre_cold, self.comp, self.reb, self.pre_hot, self.valve, self.trim)
        for i, u in enumerate(units):
            fs.ConnectObjects(self.s[i].GraphicObject, u.GraphicObject, -1, -1)
            fs.ConnectObjects(u.GraphicObject, self.s[i + 1].GraphicObject, -1, -1)
        for i, name, heat_in in ((0, "Q-E101c", True), (1, "W-K101", True), (2, "Q-E102", False),
                                 (3, "Q-E101h", False), (5, "Q-E103", False)):
            e = add(OT.EnergyStream, 600 + 140 * i, y0 + 120, name)
            a, b = (e, units[i]) if heat_in else (units[i], e)
            fs.ConnectObjects(a.GraphicObject, b.GraphicObject, -1, -1)
        top = self.s[0]
        top.SetOverallComposition(Array[Double](list(composition)))
        top.SetPressure(p_top * ATM)
        top.SetMolarFlow(flow_mol_s)
        top.SetFlashSpec("PVF")
        top.Phases[2].Properties.molarfraction = 1.0
        self.pre_cold.CalcMode = Heater.CalculationMode.OutletTemperature
        self.comp.CalcMode = Compressor.CalculationMode.OutletPressure
        self.comp.ProcessPath = type(self.comp.ProcessPath).Polytropic
        self.comp.PolytropicEfficiency = 100 * poly_eff
        self.reb.CalcMode = Cooler.CalculationMode.OutletTemperature
        self.pre_hot.CalcMode = Cooler.CalculationMode.HeatRemoved
        self.valve.CalcMode = Valve.CalculationMode.OutletPressure
        self.valve.OutletPressure = p_top * ATM
        self.trim.CalcMode = Cooler.CalculationMode.OutletVaporFraction
        self.trim.OutletVaporFraction = 0.0
        self._run(24.0, 344.0, 355.0, 0.0)
        self.T_overhead = top.GetTemperature()

    def _run(self, p_out, t_suction, t_hot_out, q_pre):
        self.pre_cold.OutletTemperature = t_suction
        self.comp.POut = p_out * ATM
        self.reb.OutletTemperature = t_hot_out
        self.pre_hot.DeltaQ = q_pre
        _solve(self.fs)

    def solve(self, p_out, t_suction, t_hot_out):
        """Pressures in atm, temperatures in K, duties in kW. t_suction=None means no preheater."""
        t_in = t_suction or self.T_overhead + 0.01
        self._run(p_out, t_in, t_hot_out, 0.0)
        self._run(p_out, t_in, t_hot_out, abs(self.pre_cold.DeltaQ))   # preheater heat balance
        t = [s.GetTemperature() for s in self.s]
        return dict(P_out=p_out, T_suction=t_in, T_hot_out=t_hot_out, W=abs(self.comp.DeltaQ),
                    Q_reb=abs(self.reb.DeltaQ), Q_pre=abs(self.pre_cold.DeltaQ), Q_trim=abs(self.trim.DeltaQ),
                    T_discharge=t[2], T_subcooled=t[4], T_drum=t[6],
                    vapour_left=float(self.s[3].Phases[2].Properties.molarfraction or 0))

    def stream_table(self):
        rows = []
        for name, s in zip(self.STREAMS, self.s, strict=False):
            rows.append(dict(stream=name, T_K=s.GetTemperature(), P_atm=s.GetPressure() / ATM,
                             vapour_fraction=float(s.Phases[2].Properties.molarfraction or 0),
                             flow_kmol_h=s.GetMolarFlow() * 3.6, flow_t_h=s.GetMassFlow() * 3.6,
                             enthalpy_kJ_kg=s.GetMassEnthalpy()))
        return rows
