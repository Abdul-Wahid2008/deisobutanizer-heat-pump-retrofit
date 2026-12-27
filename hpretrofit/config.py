"""Loads params.yaml and derives the base electricity price from the published tariff."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RESULTS, FIGURES, MODEL = ROOT / "results", ROOT / "figures", ROOT / "model"
ATM = 101325.0


def tariff_rs_kwh(t, hours):
    """All-in price per kWh for a steady load running `hours` per year, demand charged all 12 months."""
    demand = t["demand_rs_kva_month"] * 12 / (hours * t["power_factor"])
    time_of_use = (8 * t["peak_adder_rs_kwh"] - 6 * t["solar_rebate_rs_kwh"]) / 24
    energy = t["energy_rs_kwh"] * (1 - t["voltage_rebate"])
    return (energy + t["fuel_surcharge_rs_kwh"] + time_of_use + demand) * (1 + t["duty"])


def load(path=ROOT / "params.yaml"):
    p = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    eco = p["economics"]
    if eco["electricity_rs_kwh"]["base"] is None:
        eco["electricity_rs_kwh"]["base"] = round(tariff_rs_kwh(eco["tariff"], eco["hours"]["base"]), 2)
    return p


PARAMS = load()
