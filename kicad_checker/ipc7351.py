"""IPC-7351B land patterns from toleranced package dimensions.

Zmax = Lmin + 2*JT + sqrt(CL^2 + F^2 + P^2)
Gmin = Smax - 2*JH - sqrt(CS^2 + F^2 + P^2)     S = L - 2T, CS combined as RMS
Xmax = Wmin + 2*JS + sqrt(CW^2 + F^2 + P^2)

Fillet goals, round-off and courtyard excess follow IPC-7351B as tabulated in the
KiCad footprint generator (kilibs/config/ipc_configs), so nominal-density results
match the official KiCad libraries for the same package dimensions.
"""
import math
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
    kind: str = "smd"        # smd | ep | paste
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
    if not isinstance(ipc, dict) or ipc.get("family") not in ("chip", "molded", "gullwing", "no_lead"):
        raise ValueError("ipc.family must be chip, molded, gullwing or no_lead")
    density = ipc.get("density", "N")
    if density not in DENSITIES:
        raise ValueError("ipc.density must be L (least), N (nominal) or M (most)")
    if ipc["family"] in ("chip", "molded"):
        return _two_terminal(ipc, reference, density)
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
        optional += " lead_span_y_mm"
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
            if span and span.lo <= body.hi:
                raise ValueError(f"lead_span_{label}_mm must exceed body_{label}_mm for gull-wing leads")
    else:
        span_x, span_y, table_key = body_x, body_y, "no_lead"
    table = TABLES[table_key]
    if width.hi >= pitch:
        raise ValueError("terminal_width_mm max must be below pitch_mm")
    for n, extent, label in ((n_lr, body_y, "left/right"), (n_tb, body_x, "top/bottom")):
        if n and (n - 1) * pitch + width.hi > extent.hi + 1e-9 and family == "no_lead":
            raise ValueError(f"{label} terminals extend beyond the body")

    rows, sizes = [], {}
    if n_lr:
        r = land_zgx(span_x, span_x.minus_twice(term), width, table, density)
        rows.append({"axis": "X (left/right rows)", "L": span_x, "T": term, "W": width, "table": table, **r})
        sizes["x"] = r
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
    for axis, r in sizes.items():
        if r["G"] <= 0 or (r["Z"] - r["G"]) / 2 < MIN_PAD_LENGTH:
            raise ValueError(f"Computed {axis.upper()} lands do not fit: Z={r['Z']} G={r['G']}")

    omit = ipc.get("omit_positions", [])
    total = 2 * (n_lr + n_tb)
    if not isinstance(omit, list) or any(type(p) is not int or not 1 <= p <= total for p in omit) or len(set(omit)) != len(omit):
        raise ValueError(f"omit_positions: distinct position numbers 1..{total}")
    keep = ipc.get("keep_position_numbers", False)
    if not isinstance(keep, bool):
        raise ValueError("keep_position_numbers must be true or false")
    pads, leads, number = [], [], 0
    for pos, (side, k) in enumerate(_positions(n_lr, n_tb), start=1):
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
    if ep is not None:
        pads.extend(_exposed_pad(ep, ep_size))
        count += 1
    if family == "gullwing":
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
             "lead_thickness": _optional_mm(ipc, "lead_thickness_mm", 0.15)}
    return Land(name, pads, (body_x.nom, body_y.nom), height.hi, table["courtyard"][DENSITIES[density]], True,
                rows=rows, notes=notes, warnings=warnings, leads=leads, model=model)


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
