"""IPC-7351B land patterns from toleranced package dimensions.

Zmax = Lmin + 2*JT + sqrt(CL^2 + F^2 + P^2)
Gmin = Smax - 2*JH - sqrt(CS^2 + F^2 + P^2)     S = L - 2T, CS combined as RMS
Xmax = Wmin + 2*JS + sqrt(CW^2 + F^2 + P^2)

Fillet goals, round-off and courtyard excess follow IPC-7351B as tabulated in the
KiCad footprint generator (kilibs/config/ipc_configs), so nominal-density results
match the official KiCad libraries for the same package dimensions.
"""
import math
import re
from dataclasses import dataclass, field

FABRICATION_TOL = 0.1   # F
PLACEMENT_TOL = 0.05    # P
MIN_EP_CLEARANCE = 0.2
MIN_PAD_GAP = 0.15
MIN_PAD_LENGTH = 0.2
DENSITIES = {"L": 0, "N": 1, "M": 2}

# (least, nominal, most) per density; "round" is the round-off grid for Z, G and X.
TABLES = {
    "gullwing_pitch_gt_0.625": dict(toe=(0.15, 0.35, 0.55), heel=(0.25, 0.35, 0.45), side=(0.01, 0.03, 0.05),
                                    courtyard=(0.1, 0.25, 0.5), round=0.05, ref="IPC-7351B table 3-2"),
    "gullwing_pitch_le_0.625": dict(toe=(0.15, 0.35, 0.55), heel=(0.25, 0.35, 0.45), side=(-0.04, -0.02, 0.01),
                                    courtyard=(0.1, 0.25, 0.5), round=0.05, ref="IPC-7351B table 3-3"),
    "no_lead": dict(toe=(0.2, 0.3, 0.4), heel=(0.0, 0.0, 0.0), side=(-0.04, -0.04, -0.04),
                    courtyard=(0.1, 0.25, 0.5), round=0.05, ref="IPC-7351B table 3-15"),
    "chip_lt_1608": dict(toe=(0.1, 0.2, 0.3), heel=(0.0, 0.0, 0.0), side=(-0.05, 0.0, 0.05),
                         courtyard=(0.1, 0.15, 0.2), round=0.02, ref="IPC-7351B chip, body < 1608 metric"),
    "chip": dict(toe=(0.15, 0.35, 0.55), heel=(0.0, 0.0, 0.0), side=(-0.05, 0.0, 0.05),
                 courtyard=(0.1, 0.25, 0.5), round=0.05, ref="IPC-7351B chip, body >= 1608 metric"),
    # Inward L-bend leads: the outer land edge carries the IPC heel goal, the inner edge the toe goal.
    "molded": dict(toe=(0.2, 0.5, 0.8), heel=(0.07, 0.15, 0.25), side=(-0.1, -0.05, 0.01),
                   courtyard=(0.1, 0.25, 0.5), round=0.05, ref="IPC-7351B molded body, inward L-bend"),
}

# Through-hole, IPC-2222 / IPC-7251 levels C, B, A (= densities L, N, M):
# finished hole = maximum lead diameter (diagonal for rectangular leads) + allowance;
# land = hole + 2 x minimum annular ring + fabrication allowance (IPC-2221).
THT_HOLE_ALLOWANCE = (0.15, 0.20, 0.25)
THT_FAB_ALLOWANCE = (0.4, 0.5, 0.6)
THT_MIN_ANNULAR_RING = 0.05
THT_MIN_PAD_GAP = 0.25          # copper web between neighbouring THT lands (wave and selective soldering)
THT_ROUND = 0.05

# IPC-7352 table 3-11: land diameter = nominal ball diameter * (1 + ratio), per density (L, N, M).
BGA_RATIO = {"collapsible": (-0.25, -0.20, -0.15), "non_collapsible": (0.05, 0.10, 0.15)}
BGA_COURTYARD = (0.5, 1.0, 2.0)
# JEDEC JESD95-1 ball rows: I, O, Q, S, X and Z are never used.
ROW_LETTERS = "ABCDEFGHJKLMNPRTUVWY"
ROW_NAMES = list(ROW_LETTERS) + [a + b for a in ROW_LETTERS for b in ROW_LETTERS]

CHIP_PREFIX = {"R": "RESC", "C": "CAPC", "L": "INDC", "FB": "INDC", "D": "DIOC", "LED": "LEDC", "F": "FUSC"}
MOLDED_PREFIX = {"C": "CAPMP", "D": "DIOM", "L": "INDM", "R": "RESM", "F": "FUSM"}


@dataclass(frozen=True)
class Dim:
    """A toleranced dimension; rms is the statistical tolerance used by IPC."""
    lo: float
    hi: float
    nom: float
    rms: float

    @classmethod
    def parse(cls, value, label):
        if type(value) in (int, float):
            value = [value]
        if not isinstance(value, list) or not 1 <= len(value) <= 3:
            raise ValueError(f"{label}: give a number or [min, max] or [min, nominal, max] in mm")
        for n in value:
            if type(n) not in (int, float) or not math.isfinite(n) or not 0 < n < 1000:
                raise ValueError(f"{label}: invalid dimension {n!r}")
        lo, hi = value[0], value[-1]
        nom = value[1] if len(value) == 3 else (lo + hi) / 2
        if not lo <= nom <= hi:
            raise ValueError(f"{label}: expected min <= nominal <= max, got {value}")
        return cls(lo, hi, nom, hi - lo)

    @property
    def tol(self):
        return self.hi - self.lo

    @property
    def max_rms(self):
        return self.hi - (self.tol - self.rms) / 2

    @property
    def min_rms(self):
        return self.lo + (self.tol - self.rms) / 2

    def minus_twice(self, other):
        """self - 2*other, e.g. inner span S = L - 2T, with RMS-combined tolerance."""
        lo, hi = self.lo - 2 * other.hi, self.hi - 2 * other.lo
        rms = min(math.sqrt(self.rms ** 2 + 2 * other.rms ** 2), hi - lo)
        return Dim(lo, hi, self.nom - 2 * other.nom, rms)


@dataclass
class Pad:
    number: str
    x: float
    y: float
    w: float
    h: float
    kind: str = "smd"        # smd | ep | tab | paste | ball | tht
    drill: float = 0.0       # tht only
    side: str = ""           # left | right | top | bottom for terminal pads


@dataclass
class Land:
    name: str
    pads: list
    body: tuple
    height: float
    courtyard: float
    polarized: bool
    rows: list = field(default_factory=list)      # calculation table for the report
    notes: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    leads: list = field(default_factory=list)     # (side, along, width) for the 3D model
    model: dict = field(default_factory=dict)
    body_center: tuple = (0.0, 0.0)              # body centre in footprint coordinates
    origin: tuple = (0.0, 0.0)                   # footprint origin in land coordinates (pin 1 for THT)


def snap(value, base):
    # Half-up on a cleaned quotient: plain round() flips ties on float noise (1.55/0.02).
    return round(math.floor(round(value / base, 9) + 0.5) * base, 6)


def ceil_to(value, base):
    return round(math.ceil(round(value / base, 9)) * base, 6)


def land_zgx(outer, inner, width, table, density):
    i = DENSITIES[density]
    f2p2 = FABRICATION_TOL ** 2 + PLACEMENT_TOL ** 2
    z = outer.min_rms + 2 * table["toe"][i] + math.sqrt(outer.rms ** 2 + f2p2)
    g = inner.max_rms - 2 * table["heel"][i] - math.sqrt(inner.rms ** 2 + f2p2)
    x = width.min_rms + 2 * table["side"][i] + math.sqrt(width.rms ** 2 + f2p2)
    base = table["round"]
    return {"Z_raw": z, "G_raw": g, "X_raw": x, "Z": snap(z, base), "G": snap(g, base), "X": snap(x, base),
            "toe": table["toe"][i], "heel": table["heel"][i], "side": table["side"][i]}


def _code(value, scale=100):
    return str(round(value * scale))


def _fields(obj, required, optional, where):
    if not isinstance(obj, dict):
        raise ValueError(f"{where}: expected an object")
    missing = set(required.split()) - set(obj)
    extra = set(obj) - set(required.split()) - set(optional.split())
    if missing or extra:
        raise ValueError(f"{where}: missing {sorted(missing)}, unknown {sorted(extra)}")


def _optional_mm(ipc, key, default):
    value = ipc.get(key, default)
    if type(value) not in (int, float) or not 0 <= value <= 5:
        raise ValueError(f"{key}: expected 0 to 5 mm")
    return float(value)


def _count(value, label, minimum=0):
    if type(value) is not int or not minimum <= value <= 256:
        raise ValueError(f"{label}: expected a whole number from {minimum} to 256")
    return value


def calculate(ipc, reference):
    """Land pattern for one spec["ipc"] object. Raises ValueError on inconsistent input."""
    if not isinstance(ipc, dict) or ipc.get("family") not in ("chip", "molded", "gullwing", "no_lead", "bga", "tht"):
        raise ValueError("ipc.family must be chip, molded, gullwing, no_lead, bga or tht")
    density = ipc.get("density", "N")
    if density not in DENSITIES:
        raise ValueError("ipc.density must be L (least), N (nominal) or M (most)")
    if ipc["family"] in ("chip", "molded"):
        return _two_terminal(ipc, reference, density)
    if ipc["family"] == "bga":
        return _bga(ipc, density)
    if ipc["family"] == "tht":
        return _tht(ipc, density)
    return _rows(ipc, density)


def _two_terminal(ipc, reference, density):
    family = ipc["family"]
    common = "family body_x_mm body_y_mm height_mm terminal_length_mm"
    _fields(ipc, common + (" terminal_width_mm" if family == "molded" else ""),
            "density polarized ipc_prefix" + (" standoff_mm" if family == "molded" else ""), "ipc")
    body_x = Dim.parse(ipc["body_x_mm"], "body_x_mm")
    body_y = Dim.parse(ipc["body_y_mm"], "body_y_mm")
    height = Dim.parse(ipc["height_mm"], "height_mm")
    term = Dim.parse(ipc["terminal_length_mm"], "terminal_length_mm")
    width = Dim.parse(ipc["terminal_width_mm"], "terminal_width_mm") if family == "molded" else body_y
    if 2 * term.hi >= body_x.lo:
        raise ValueError("terminal_length_mm: two terminals do not fit in body_x_mm")
    if family == "chip":
        table_key = "chip_lt_1608" if body_x.nom < 1.6 else "chip"
    else:
        table_key = "molded"
    table = TABLES[table_key]
    r = land_zgx(body_x, body_x.minus_twice(term), width, table, density)
    z, g, x = r["Z"], r["G"], r["X"]
    if g <= 0 or (z - g) / 2 < MIN_PAD_LENGTH:
        raise ValueError(f"Computed lands do not fit: Z={z} G={g}")
    length, center = round((z - g) / 2, 6), round((z + g) / 4, 6)
    pads = [Pad("1", -center, 0, length, x, side="left"), Pad("2", center, 0, length, x, side="right")]
    prefixes = CHIP_PREFIX if family == "chip" else MOLDED_PREFIX
    prefix = ipc.get("ipc_prefix") or prefixes.get(reference)
    notes = []
    if not prefix:
        prefix = "CHIP" if family == "chip" else "MOLD"
        notes.append(f"No IPC name prefix known for reference {reference}; set ipc.ipc_prefix (RESC, CAPC, DIOM ...).")
    name = f"{prefix}{_code(body_x.nom, 10).zfill(2)}{_code(body_y.nom, 10).zfill(2)}X{_code(height.hi)}{density}"
    polarized = ipc.get("polarized", False)
    if not isinstance(polarized, bool):
        raise ValueError("ipc.polarized must be true or false")
    row = {"axis": "X (pad 1 left, pad 2 right)", "L": body_x, "T": term, "W": width, "table": table, **r}
    return Land(name, pads, (body_x.nom, body_y.nom), height.hi, table["courtyard"][DENSITIES[density]], polarized,
                rows=[row], notes=notes,
                model={"family": family, "body": (body_x.nom, body_y.nom), "height": height.hi, "terminal": term.nom,
                       "terminal_width": width.nom, "reference": reference,
                       "standoff": _optional_mm(ipc, "standoff_mm", 0.1)})


def _positions(n_lr, n_tb):
    """Counter-clockwise terminal positions from pin 1 at top-left (board top view, Y down)."""
    out = []
    for i in range(n_lr):
        out.append(("left", (i - (n_lr - 1) / 2)))
    for i in range(n_tb):
        out.append(("bottom", (i - (n_tb - 1) / 2)))
    for i in range(n_lr):
        out.append(("right", ((n_lr - 1) / 2 - i)))
    for i in range(n_tb):
        out.append(("top", ((n_tb - 1) / 2 - i)))
    return out


def _rows(ipc, density):
    family = ipc["family"]
    required = ("family pitch_mm pins_left_right body_x_mm body_y_mm height_mm "
                "terminal_length_mm terminal_width_mm")
    optional = "density pins_top_bottom omit_positions keep_position_numbers exposed_pad ipc_prefix standoff_mm lead_thickness_mm"
    if family == "gullwing":
        required += " lead_span_x_mm"
        optional += " lead_span_y_mm tab"
    _fields(ipc, required, optional, "ipc")
    n_lr = _count(ipc["pins_left_right"], "pins_left_right")
    n_tb = _count(ipc.get("pins_top_bottom", 0), "pins_top_bottom")
    if n_lr == 0 and n_tb == 0:
        raise ValueError("No terminal positions: set pins_left_right and/or pins_top_bottom")
    pitch = ipc["pitch_mm"]
    if type(pitch) not in (int, float) or not 0.2 <= pitch <= 10:
        raise ValueError("pitch_mm: expected 0.2 to 10")
    body_x = Dim.parse(ipc["body_x_mm"], "body_x_mm")
    body_y = Dim.parse(ipc["body_y_mm"], "body_y_mm")
    height = Dim.parse(ipc["height_mm"], "height_mm")
    term = Dim.parse(ipc["terminal_length_mm"], "terminal_length_mm")
    width = Dim.parse(ipc["terminal_width_mm"], "terminal_width_mm")
    if family == "gullwing":
        span_x = Dim.parse(ipc["lead_span_x_mm"], "lead_span_x_mm")
        if n_tb and "lead_span_y_mm" not in ipc:
            raise ValueError("lead_span_y_mm is required when pins_top_bottom > 0")
        span_y = Dim.parse(ipc["lead_span_y_mm"], "lead_span_y_mm") if n_tb else None
        table_key = "gullwing_pitch_gt_0.625" if pitch > 0.625 else "gullwing_pitch_le_0.625"
        for span, body, label in ((span_x, body_x, "x"), (span_y, body_y, "y")):
            if span and span.lo <= body.hi and not ("tab" in ipc and label == "x"):
                raise ValueError(f"lead_span_{label}_mm must exceed body_{label}_mm for gull-wing leads")
    else:
        span_x, span_y, table_key = body_x, body_y, "no_lead"
    table = TABLES[table_key]
    tab = _parse_tab(ipc, n_tb, span_x, body_x) if "tab" in ipc else None
    if width.hi >= pitch:
        raise ValueError("terminal_width_mm max must be below pitch_mm")
    for n, extent, label in ((n_lr, body_y, "left/right"), (n_tb, body_x, "top/bottom")):
        if n and (n - 1) * pitch + width.hi > extent.hi + 1e-9 and family == "no_lead":
            raise ValueError(f"{label} terminals extend beyond the body")

    rows, sizes = [], {}
    if n_lr:
        r = land_zgx(span_x, span_x.minus_twice(term), width, table, density)
        axis = "X (left leads)" if tab else "X (left/right rows)"
        rows.append({"axis": axis, "L": span_x, "T": term, "W": width, "table": table, **r})
        sizes["x"] = r
    if tab:
        tab_table = table if tab["style"] == "gullwing" else dict(table, heel=(0.0, 0.0, 0.0),
                                                                     ref=table["ref"] + ", heel 0 (flat lug)")
        tab_term = term if tab["style"] == "gullwing" else tab["length"]
        r = land_zgx(span_x, span_x.minus_twice(tab_term), tab["width"], tab_table, density)
        rows.append({"axis": f"X (tab {tab['number']}, {tab['style']})", "L": span_x, "T": tab_term,
                     "W": tab["width"], "table": tab_table, **r})
        tab["r"] = r
    if n_tb:
        r = land_zgx(span_y, span_y.minus_twice(term), width, table, density)
        rows.append({"axis": "Y (top/bottom rows)", "L": span_y, "T": term, "W": width, "table": table, **r})
        sizes["y"] = r

    notes, warnings = [], []
    ep = ipc.get("exposed_pad")
    ep_size = None
    if ep is not None:
        _fields(ep, "number size_mm", "paste_coverage paste_grid", "ipc.exposed_pad")
        ep_size = [Dim.parse(v, "exposed_pad.size_mm").nom for v in ep["size_mm"]] if isinstance(ep["size_mm"], list) \
            and len(ep["size_mm"]) == 2 else None
        if ep_size is None:
            raise ValueError("exposed_pad.size_mm: expected [x, y] copper land size")
        for axis, half_ep in (("x", ep_size[0] / 2), ("y", ep_size[1] / 2)):
            if axis not in sizes:
                continue
            r = sizes[axis]
            if r["G"] / 2 - half_ep < MIN_EP_CLEARANCE:
                new_g = ceil_to(2 * (half_ep + MIN_EP_CLEARANCE), 0.05)
                notes.append(f"{axis.upper()} rows: inner pad edge moved out from G={r['G']} to G={new_g} "
                             f"to keep {MIN_EP_CLEARANCE} mm copper clearance to the exposed pad.")
                r["G"] = new_g
    for axis, r in list(sizes.items()) + ([("tab", tab["r"])] if tab else []):
        # A flat lug may reach past the centre: its inner edge G/2 is then negative, which is fine.
        lug = axis == "tab" and tab["style"] == "flat_lug"
        if (r["G"] <= 0 and not lug) or (r["Z"] - r["G"]) / 2 < MIN_PAD_LENGTH:
            raise ValueError(f"Computed {axis.upper()} lands do not fit: Z={r['Z']} G={r['G']}")

    omit = ipc.get("omit_positions", [])
    total = n_lr if tab else 2 * (n_lr + n_tb)
    if not isinstance(omit, list) or any(type(p) is not int or not 1 <= p <= total for p in omit) or len(set(omit)) != len(omit):
        raise ValueError(f"omit_positions: distinct position numbers 1..{total}")
    keep = ipc.get("keep_position_numbers", False)
    if not isinstance(keep, bool):
        raise ValueError("keep_position_numbers must be true or false")
    pads, leads, number = [], [], 0
    positions = _positions(n_lr, n_tb)[:n_lr] if tab else _positions(n_lr, n_tb)
    for pos, (side, k) in enumerate(positions, start=1):
        if pos in omit:
            continue
        number += 1
        label = str(pos if keep else number)
        along = round(k * pitch, 6)
        if side in ("left", "right"):
            r = sizes["x"]
            c, length = round((r["Z"] + r["G"]) / 4, 6), round((r["Z"] - r["G"]) / 2, 6)
            x = -c if side == "left" else c
            pads.append(Pad(label, x, along, length, r["X"], side=side))
        else:
            r = sizes["y"]
            c, length = round((r["Z"] + r["G"]) / 4, 6), round((r["Z"] - r["G"]) / 2, 6)
            y = c if side == "bottom" else -c
            pads.append(Pad(label, along, y, r["X"], length, side=side))
        leads.append((side, along))
    count = len(pads)
    body_cx = 0.0
    if tab:
        r = tab["r"]
        if any(p.number == tab["number"] for p in pads):
            notes.append(f"Tab and a lead share number {tab['number']} (one net, e.g. SOT-223 TabPin2).")
        tab_pad = Pad(tab["number"], round((r["Z"] + r["G"]) / 4, 6), 0.0, round((r["Z"] - r["G"]) / 2, 6),
                      r["X"], kind="smd" if tab["style"] == "gullwing" else "tab", side="right")
        pads.append(tab_pad)
        count += 1
        if tab["style"] == "flat_lug":
            # Large tab: paste in a 2 x 2 window grid at 70 % coverage, like KiCad's DPAK footprints.
            windows = _exposed_pad({"number": tab["number"], "paste_coverage": 0.7, "paste_grid": [2, 2]},
                                   [tab_pad.w, tab_pad.h])[1:]
            for w in windows:
                w.x = round(w.x + tab_pad.x, 6)
            pads.extend(windows)
            notes.append(f"Tab {tab['number']} paste: 2 x 2 windows, 70 % of the tab land.")
            body_cx = round(span_x.nom / 2 - tab["projection"].nom - body_x.nom / 2, 6)
            notes.append("Flat-lug tab: toe goal from the gull-wing table at the tab end, heel 0 because the "
                         "tab's inner end is under the body. Origin is the centre of the lead-tip to tab-tip span.")
            warnings.append(f"Tab {tab['number']}: compare this land with the manufacturer's recommended "
                            "DPAK/D2PAK land; for power parts the tab land also sets thermal performance.")
    if ep is not None:
        pads.extend(_exposed_pad(ep, ep_size))
        count += 1
    if tab:
        prefix, size = ("SOT" if tab["style"] == "gullwing" else "TO"), _code(span_x.nom)
    elif family == "gullwing":
        if n_tb:
            prefix, size = "QFP", f"{_code(span_x.nom)}X{_code(span_y.nom)}"
        else:
            prefix = "SOT" if total <= 6 else ("SOIC" if abs(pitch - 1.27) < 1e-9 else "SOP")
            size = _code(span_x.nom)
    else:
        prefix = "QFN" if n_tb and n_lr else "SON"
        size = f"{_code(body_x.nom)}X{_code(body_y.nom)}"
    prefix = ipc.get("ipc_prefix") or prefix
    name = f"{prefix}{_code(pitch)}P{size}X{_code(height.hi)}-{count}{density}"
    model = {"family": family, "body": (body_x.nom, body_y.nom), "height": height.hi, "terminal": term.nom,
             "terminal_width": width.nom, "span": (span_x.nom, span_y.nom if span_y else body_y.nom),
             "ep": ep_size, "standoff": _optional_mm(ipc, "standoff_mm", 0.1 if family == "gullwing" else 0.02),
             "lead_thickness": _optional_mm(ipc, "lead_thickness_mm", 0.15), "body_cx": body_cx,
             "tab": tab and {"style": tab["style"], "width": tab["width"].nom,
                             "length": tab["length"].nom if tab["style"] == "flat_lug" else term.nom,
                             "projection": tab["projection"].nom if tab["style"] == "flat_lug" else 0.0}}
    return Land(name, pads, (body_x.nom, body_y.nom), height.hi, table["courtyard"][DENSITIES[density]], True,
                rows=rows, notes=notes, warnings=warnings, leads=leads, model=model, body_center=(body_cx, 0.0))


def _parse_tab(ipc, n_tb, span_x, body_x):
    """SOT-223 style (gull-wing tab lead) or DPAK style (flat lug under the body) on the right side."""
    tab = ipc["tab"]
    if not isinstance(tab, dict):
        raise ValueError("ipc.tab: expected an object")
    style = tab.get("style")
    if style == "gullwing":
        _fields(tab, "style number width_mm", "", "ipc.tab")
    elif style == "flat_lug":
        _fields(tab, "style number width_mm length_mm projection_mm", "", "ipc.tab")
    else:
        raise ValueError("ipc.tab.style must be gullwing (SOT-223) or flat_lug (DPAK, D2PAK)")
    if n_tb:
        raise ValueError("ipc.tab: leads are on the left only; pins_top_bottom must be 0")
    number = tab["number"]
    if not isinstance(number, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", number):
        raise ValueError("ipc.tab.number: expected the pad number as text, e.g. \"4\"")
    out = {"style": style, "number": number, "width": Dim.parse(tab["width_mm"], "tab.width_mm")}
    if out["width"].hi >= body_x.hi * 3:
        raise ValueError("tab.width_mm looks wrong: wider than three body lengths")
    if style == "flat_lug":
        out["length"] = Dim.parse(tab["length_mm"], "tab.length_mm")
        out["projection"] = Dim.parse(tab["projection_mm"], "tab.projection_mm")
        if out["length"].hi >= span_x.lo or out["projection"].hi >= out["length"].lo:
            raise ValueError("tab: expected projection_mm < length_mm < lead_span_x_mm")
        if out["projection"].nom + body_x.nom >= span_x.lo:
            raise ValueError("tab: body_x_mm + projection_mm leave no room for the leads inside lead_span_x_mm")
    elif span_x.lo <= body_x.hi:
        raise ValueError("lead_span_x_mm must exceed body_x_mm for gull-wing leads")
    return out


def _exposed_pad(ep, size):
    number = ep["number"]
    coverage = ep.get("paste_coverage", 0.6)
    if type(coverage) not in (int, float) or not 0.2 <= coverage <= 1:
        raise ValueError("exposed_pad.paste_coverage: expected 0.2 to 1")
    grid = ep.get("paste_grid") or [max(1, math.ceil(round(s / 1.6, 6))) for s in size]
    if not isinstance(grid, list) or len(grid) != 2 or any(type(n) is not int or not 1 <= n <= 10 for n in grid):
        raise ValueError("exposed_pad.paste_grid: expected [columns, rows] from 1 to 10")
    pads = [Pad(number, 0, 0, size[0], size[1], kind="ep")]
    scale = math.sqrt(coverage)
    cells = [s / n for s, n in zip(size, grid)]
    window = [round(c * scale, 3) for c in cells]
    for i in range(grid[0]):
        for j in range(grid[1]):
            x = round(-size[0] / 2 + cells[0] * (i + 0.5), 6)
            y = round(-size[1] / 2 + cells[1] * (j + 0.5), 6)
            pads.append(Pad("", x, y, window[0], window[1], kind="paste"))
    return pads


def _ball_names(spec, cols, rows):
    """Expand omit_balls entries: ball names (A1) or inclusive rectangles (C3:H8)."""
    if not isinstance(spec, list):
        raise ValueError("omit_balls: expected a list such as [\"A1\", \"C3:H8\"]")
    row_index = {name: i for i, name in enumerate(ROW_NAMES[:rows])}

    def parse(name):
        m = re.fullmatch(r"([A-Z]{1,2})(\d{1,3})", name) if isinstance(name, str) else None
        if not m or m.group(1) not in row_index or not 1 <= int(m.group(2)) <= cols:
            raise ValueError(f"omit_balls: {name!r} is not a ball of a {rows}-row x {cols}-column array")
        return row_index[m.group(1)], int(m.group(2))

    out = set()
    for entry in spec:
        if isinstance(entry, str) and ":" in entry:
            (r0, c0), (r1, c1) = (parse(part) for part in entry.split(":", 1))
            out |= {(r, c) for r in range(min(r0, r1), max(r0, r1) + 1) for c in range(min(c0, c1), max(c0, c1) + 1)}
        else:
            out.add(parse(entry))
    return out


def _bga(ipc, density):
    _fields(ipc, "family pitch_mm columns rows body_x_mm body_y_mm height_mm ball_diameter_mm",
            "density pitch_y_mm ball_type pad_diameter_mm omit_balls ipc_prefix standoff_mm", "ipc")
    cols = _count(ipc["columns"], "columns", 1)
    rows = _count(ipc["rows"], "rows", 1)
    if rows > len(ROW_NAMES):
        raise ValueError("rows: too many rows for JEDEC ball names")
    pitch_x = ipc["pitch_mm"]
    pitch_y = ipc.get("pitch_y_mm", pitch_x)
    for value, label in ((pitch_x, "pitch_mm"), (pitch_y, "pitch_y_mm")):
        if type(value) not in (int, float) or not 0.2 <= value <= 3:
            raise ValueError(f"{label}: expected 0.2 to 3")
    body_x = Dim.parse(ipc["body_x_mm"], "body_x_mm")
    body_y = Dim.parse(ipc["body_y_mm"], "body_y_mm")
    height = Dim.parse(ipc["height_mm"], "height_mm")
    ball = Dim.parse(ipc["ball_diameter_mm"], "ball_diameter_mm")
    if (cols - 1) * pitch_x + ball.nom > body_x.hi or (rows - 1) * pitch_y + ball.nom > body_y.hi:
        raise ValueError("The ball array does not fit inside the body")
    ball_type = ipc.get("ball_type", "collapsible")
    if ball_type not in BGA_RATIO:
        raise ValueError("ball_type must be collapsible or non_collapsible")
    i = DENSITIES[density]
    notes = []
    if "pad_diameter_mm" in ipc:
        pad = ipc["pad_diameter_mm"]
        if type(pad) not in (int, float) or not 0.1 <= pad < min(pitch_x, pitch_y):
            raise ValueError("pad_diameter_mm: expected 0.1 mm up to the pitch")
        notes.append(f"Land diameter {pad} mm from the manufacturer, not the IPC-7352 ratio.")
    else:
        pad = snap(ball.nom * (1 + BGA_RATIO[ball_type][i]), 0.01)
    omit = _ball_names(ipc.get("omit_balls", []), cols, rows)
    pads, leads = [], []
    for r in range(rows):
        y = round((r - (rows - 1) / 2) * pitch_y, 6)
        for c in range(1, cols + 1):
            if (r, c) in omit:
                continue
            x = round((c - 1 - (cols - 1) / 2) * pitch_x, 6)
            pads.append(Pad(f"{ROW_NAMES[r]}{c}", x, y, pad, pad, kind="ball"))
            leads.append((x, y))
    if not pads:
        raise ValueError("omit_balls removes every ball")
    collapse = "C" if ball_type == "collapsible" else "N"
    prefix = ipc.get("ipc_prefix") or "BGA"
    name = (f"{prefix}{len(pads)}{collapse}{_code(pitch_x)}P{cols}X{rows}_"
            f"{_code(body_x.nom)}X{_code(body_y.nom)}X{_code(height.hi)}{density}")
    row = {"axis": f"{cols} x {rows} balls", "ball": ball, "ball_type": ball_type, "ratio": BGA_RATIO[ball_type][i],
           "pad": pad, "omitted": len(omit)}
    model = {"family": "bga", "body": (body_x.nom, body_y.nom), "height": height.hi, "ball": ball.nom,
             "standoff": _optional_mm(ipc, "standoff_mm", round(0.6 * ball.nom, 3))}
    return Land(name, pads, (body_x.nom, body_y.nom), height.hi, BGA_COURTYARD[i], True,
                rows=[row], notes=notes, leads=leads, model=model)


def _tht_positions(cols, rows, numbering):
    """(column, row) in pin-number order; column 0 is left, row 0 is top (board top view)."""
    if numbering == "row_major":
        return [(c, r) for r in range(rows) for c in range(cols)]
    if numbering == "column_major":
        return [(c, r) for c in range(cols) for r in range(rows)]
    if cols != 2:
        raise ValueError("numbering counter_clockwise (DIP) needs columns = 2")
    return [(0, r) for r in range(rows)] + [(1, r) for r in reversed(range(rows))]


def _tht(ipc, density):
    _fields(ipc, "family pitch_mm columns rows body_x_mm body_y_mm height_mm",
            "density pitch_y_mm numbering omit_positions keep_position_numbers lead_diameter_mm lead_width_mm "
            "lead_thickness_mm body_offset_mm standoff_mm lead_length_below_mm hole_diameter_mm pad_diameter_mm "
            "ipc_prefix", "ipc")
    cols, rows = _count(ipc["columns"], "columns", 1), _count(ipc["rows"], "rows", 1)
    pitch_x = ipc["pitch_mm"]
    pitch_y = ipc.get("pitch_y_mm", pitch_x)
    for value, label in ((pitch_x, "pitch_mm"), (pitch_y, "pitch_y_mm")):
        if type(value) not in (int, float) or not 0.5 <= value <= 100:
            raise ValueError(f"{label}: expected 0.5 to 100 mm")
    numbering = ipc.get("numbering", "row_major")
    if numbering not in ("row_major", "column_major", "counter_clockwise"):
        raise ValueError("numbering must be row_major (headers), column_major or counter_clockwise (DIP)")
    body_x = Dim.parse(ipc["body_x_mm"], "body_x_mm")
    body_y = Dim.parse(ipc["body_y_mm"], "body_y_mm")
    height = Dim.parse(ipc["height_mm"], "height_mm")
    round_lead = "lead_diameter_mm" in ipc
    if round_lead == ("lead_width_mm" in ipc or "lead_thickness_mm" in ipc):
        raise ValueError("Give lead_diameter_mm (round leads) or lead_width_mm + lead_thickness_mm (rectangular)")
    if round_lead:
        lead = Dim.parse(ipc["lead_diameter_mm"], "lead_diameter_mm")
        lead_max, lead_text = lead.hi, f"round lead, max diameter {lead.hi}"
        lead_model = ("round", lead.nom, lead.nom)
    else:
        lw = Dim.parse(ipc["lead_width_mm"], "lead_width_mm")
        lt = Dim.parse(ipc["lead_thickness_mm"], "lead_thickness_mm")
        lead_max = math.hypot(lw.hi, lt.hi)
        lead_text = f"rectangular lead {lw.hi} x {lt.hi} max, diagonal {lead_max:.3f}"
        lead_model = ("rect", lw.nom, lt.nom)
    i = DENSITIES[density]
    notes, warnings = [], []
    if "hole_diameter_mm" in ipc:
        hole = ipc["hole_diameter_mm"]
        if type(hole) not in (int, float) or not lead_max < hole < 10:
            raise ValueError(f"hole_diameter_mm: expected more than the maximum lead size {lead_max:.3f} mm")
        notes.append(f"Hole {hole} mm given in the spec, not the IPC allowance.")
    else:
        hole = ceil_to(lead_max + THT_HOLE_ALLOWANCE[i], THT_ROUND)
    pad_ipc = ceil_to(hole + 2 * THT_MIN_ANNULAR_RING + THT_FAB_ALLOWANCE[i], THT_ROUND)
    if "pad_diameter_mm" in ipc:
        pad = ipc["pad_diameter_mm"]
        if type(pad) not in (int, float) or not hole < pad < 20:
            raise ValueError("pad_diameter_mm: expected more than the hole diameter")
        notes.append(f"Pad {pad} mm given in the spec (IPC level value {pad_ipc} mm).")
    else:
        pad = pad_ipc
    spacing = [pitch_x] if cols > 1 else []
    spacing += [pitch_y] if rows > 1 else []
    if spacing and pad > min(spacing) - THT_MIN_PAD_GAP:
        reduced = round(math.floor(round((min(spacing) - THT_MIN_PAD_GAP) / THT_ROUND, 9)) * THT_ROUND, 6)
        if reduced <= hole:
            raise ValueError(f"Pitch {min(spacing)} mm leaves no annular ring around a {hole} mm hole")
        notes.append(f"Pad reduced from {pad} to {reduced} mm to keep {THT_MIN_PAD_GAP} mm copper between lands "
                     f"at {min(spacing)} mm pitch.")
        pad = reduced
    ring = (pad - hole) / 2
    if ring < 0.15:
        warnings.append(f"Annular ring {ring:.3f} mm per side: check it with your fabricator's minimum, "
                        "or use oval pads or a smaller hole.")

    order = _tht_positions(cols, rows, numbering)
    omit = ipc.get("omit_positions", [])
    if not isinstance(omit, list) or any(type(q) is not int or not 1 <= q <= len(order) for q in omit) \
            or len(set(omit)) != len(omit):
        raise ValueError(f"omit_positions: distinct position numbers 1..{len(order)}")
    keep = ipc.get("keep_position_numbers", False)
    if not isinstance(keep, bool):
        raise ValueError("keep_position_numbers must be true or false")
    offset = ipc.get("body_offset_mm", [0, 0])
    if not isinstance(offset, list) or len(offset) != 2 or any(type(v) not in (int, float) or abs(v) > 100 for v in offset):
        raise ValueError("body_offset_mm: expected [dx, dy] from the pin array centre to the body centre")
    pads, leads, number = [], [], 0
    for pos, (c, r) in enumerate(order, start=1):
        if pos in omit:
            continue
        number += 1
        x = round((c - (cols - 1) / 2) * pitch_x, 6)
        y = round((r - (rows - 1) / 2) * pitch_y, 6)
        pads.append(Pad(str(pos if keep else number), x, y, pad, pad, kind="tht", drill=hole))
        leads.append((x, y))
    if not pads:
        raise ValueError("omit_positions removes every pin")
    first = pads[0]
    cx, cy = float(offset[0]), float(offset[1])
    for side, outside in (("left", first.x < cx - body_x.nom / 2), ("right", first.x > cx + body_x.nom / 2),
                          ("top", first.y < cy - body_y.nom / 2), ("bottom", first.y > cy + body_y.nom / 2)):
        if outside:
            first.side = side
            break
    prefix = ipc.get("ipc_prefix") or ("DIP" if numbering == "counter_clockwise" else "THT")
    pitches = _code(pitch_x) + (f"X{_code(pitch_y)}" if cols > 1 and rows > 1 else "")
    name = f"{prefix}{pitches}P_{cols}X{rows}-{len(pads)}{density}"
    row = {"axis": f"{cols} x {rows} pins", "lead": lead_text, "hole": hole, "pad": pad, "pad_ipc": pad_ipc,
           "hole_allowance": THT_HOLE_ALLOWANCE[i], "fab_allowance": THT_FAB_ALLOWANCE[i], "level": "CBA"[i]}
    model = {"family": "tht", "body": (body_x.nom, body_y.nom), "height": height.hi, "lead": lead_model,
             "standoff": _optional_mm(ipc, "standoff_mm", 0.0), "below": _optional_mm(ipc, "lead_length_below_mm", 3.0),
             "body_center": (cx, cy)}
    if model["standoff"] >= height.hi:
        raise ValueError("standoff_mm must be below the maximum height")
    return Land(name, pads, (body_x.nom, body_y.nom), height.hi, TABLES["chip"]["courtyard"][i], True,
                rows=[row], notes=notes, warnings=warnings, leads=leads, model=model,
                body_center=(cx, cy), origin=(first.x, first.y))
