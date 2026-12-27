// The same cost and CO2 equations as hpretrofit/economics.py. tests/test_dashboard.py checks that both agree.
function atPressure(points, p) {
  const n = points.length;
  let i = 1;
  while (i < n - 1 && points[i].P_out < p) i++;
  const a = points[i - 1], b = points[i];
  const t = Math.min(1, Math.max(0, (p - a.P_out) / (b.P_out - a.P_out)));
  const out = { P_out: p };
  for (const k of ["W", "Q_reb", "A_reb", "A_pre", "T_discharge"]) out[k] = a[k] + t * (b[k] - a[k]);
  return out;
}

function evaluate(c, v, k) {
  const use = Math.min(1, k.Q_reb / c.Q_reb);
  const power = c.W * use / k.motor_eff, heat = c.Q_reb * use, steam = k.Q_reb - heat;
  const trim = k.Q_cond + c.W * use - heat;
  const scale = k.ms_index / 280;
  const exch = (a, fd, fp) => scale * 474.668 * Math.pow(a, 0.65) * (2.29 + fd + fp);
  const comp = scale * 658.27 * Math.pow(c.W * use, 0.82) * 3.11;
  const reb = exch(c.A_reb * use, 1.35, c.P_out > 27.2 ? 0.52 : 0.25);
  const pre = c.A_pre > 0 ? exch(c.A_pre * use, 0.8, 0.25) : 0;
  const capex = (comp + reb + pre) * v.capex * (1 + k.contingency) * k.rs_per_usd / 1e7;
  const gj = 3.6e-3 * k.hours;
  const rsSteam = v.gas / 1.05506 / 0.901 / k.boiler_eff * k.rs_per_usd, rsCool = k.cooling_usd_gj * k.rs_per_usd;
  const before = (k.Q_reb * rsSteam + k.Q_cond * rsCool) * gj / 1e7;
  const after = (power * k.hours * v.elec + (steam * rsSteam + trim * rsCool) * gj) / 1e7;
  const saving = before - after - k.maintenance_frac * capex;
  let annuity = 0;
  for (let i = 1; i <= k.years; i++) annuity += Math.pow(1 + k.discount, -i);
  const ef = k.fuel_kg_gj / k.boiler_eff * 3.6 / 1000;
  const co2 = (power * v.grid + steam * ef) / 1000, co2Base = k.Q_reb * ef / 1000;
  return { power, heat, steam, trim, capex, saving, payback: saving > 0 ? capex / saving : Infinity,
           npv: saving * annuity - capex, co2, cut: 100 * (1 - co2 / co2Base), tonnes: (co2Base - co2) * k.hours };
}

if (typeof module !== "undefined") module.exports = { atPressure, evaluate };
