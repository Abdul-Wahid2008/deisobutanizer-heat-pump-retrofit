"""Process flow diagram as SVG. The dashboard updates the numbers through the element ids."""


def svg(v):
    """v: dict of the strings shown on the diagram."""
    def path(d, cls):
        return f'<path d="{d}" class="halo"/><path d="{d}" class="{cls}" marker-end="url(#{cls}-tip)"/>'

    def text(x, y, s, anchor="middle", cls="", id_=""):
        ident = f' id="{id_}"' if id_ else ""
        return f'<text x="{x}" y="{y}" text-anchor="{anchor}" class="{cls}"{ident}>{s}</text>'

    def exchanger(x, y, cls):
        return f'<circle cx="{x}" cy="{y}" r="21" class="{cls}"/><path d="M{x-21} {y}h10l6 -9 10 18 6 -9h10" class="mark"/>'

    tips = "".join(f'<marker id="{c}-tip" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto">'
                   f'<path d="M0 0L8 4L0 8z" class="{c}-fill"/></marker>' for c in ("vap", "liq", "util"))
    parts = [
        f"<defs>{tips}</defs>",
        path("M190 62V42H319", "vap"), path("M361 42H468", "vap"), path("M512 42H590V312H362", "vap"),
        path("M340 291V64", "liq"), path("M340 21V12H700V58", "liq"),
        path("M700 82V119", "liq"), path("M700 161V196", "liq"),
        path("M650 214H222V104H212", "liq"), path("M750 214H792", "liq"),
        path("M212 330H319", "liq"), path("M340 333V352H262V290H212", "vap"),
        path("M168 330H101", "liq"), path("M80 291V274H168", "vap"), path("M190 366V398H262", "liq"),
        path("M18 312H59", "util"), path("M491 100V64", "util"), path("M88 214H168", "liq"),
        '<rect x="168" y="62" width="44" height="304" rx="20" class="old"/>',
        "".join(f'<path d="M172 {y}h36" class="tray"/>' for y in range(96, 345, 20)),
        exchanger(340, 42, "new"), exchanger(340, 312, "new"), exchanger(80, 312, "old"), exchanger(700, 140, "old"),
        '<path d="M470 24L512 34V50L470 60z" class="new"/>',
        '<path d="M688 58h24l-24 24h24z" class="new"/>',
        '<rect x="650" y="198" width="100" height="32" rx="16" class="old"/>',
        text(80, 206, "Feed"),
        text(270, 402, "n-Butane", "start"), text(794, 250, "Isobutane", "end"),
        text(362, 72, "E-101", "start", "name"), text(362, 90, "preheater", "start", "name"),
        text(491, 118, "K-101 compressor", cls="name"),
        text(491, 136, v["power"], cls="val", id_="pfd-power"),
        text(372, 340, "E-102 new reboiler", "start", "name"), text(372, 358, v["heat"], "start", "val", "pfd-heat"),
        text(76, 356, "E-104 steam", cls="name"), text(76, 374, v["steam"], cls="val", id_="pfd-steam"),
        text(730, 136, "E-103", "start", "name"), text(730, 154, "trim", "start", "name"),
        text(722, 74, "V-101", "start", "name"), text(700, 219, "Drum", cls="name"),
        text(580, 180, v["discharge"], "end", "dim", "pfd-discharge"),
        text(200, 30, v["overhead"], "start", "dim"), text(330, 180, v["condensate"], "end", "dim", "pfd-cond"),
    ]
    return ('<svg viewBox="0 0 800 412" class="pfd" role="img" aria-label="Process flow diagram: overhead vapour is preheated, '
            'compressed, condensed in the new reboiler, and returned to the reflux drum">' + "".join(parts) + "</svg>")


CSS = """
.pfd{width:100%;height:auto;display:block}.pfd path{fill:none}
.pfd .vap,.pfd .liq,.pfd .util{stroke-width:2.2;stroke-linejoin:round}.pfd .vap{stroke:var(--vap)}.pfd .liq{stroke:var(--liq)}
.pfd .util{stroke:var(--dim)}.pfd .vap-fill{fill:var(--vap)}.pfd .liq-fill{fill:var(--liq)}.pfd .util-fill{fill:var(--dim)}
.pfd .halo{stroke:var(--bg);stroke-width:8}.pfd .old,.pfd path.old{fill:var(--bg);stroke:var(--ink);stroke-width:1.6}
.pfd .new,.pfd path.new{fill:var(--tint);stroke:var(--accent);stroke-width:2.2}.pfd .mark{stroke:var(--ink);stroke-width:1.3}
.pfd .tray{stroke:var(--dim);stroke-width:1}.pfd text{font-size:15px;fill:var(--ink)}
.pfd .val{font-weight:700}.pfd .dim{fill:var(--dim);font-size:14px}
"""
