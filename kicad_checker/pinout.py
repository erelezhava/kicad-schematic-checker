"""Import FPGA/MCU pin tables from vendor package files into a generate-part spec.

Formats: AMD/Xilinx package files (<device><package>pkg.txt: one row per ball),
Intel/Altera pin-out files (tab-separated, one ball column per package) and Lattice pinout CSVs
(one ball column per package). The importer reads names and banks only; electrical types are
assigned from the pin name and must be reviewed.
"""
import csv
import io
import json
import re
from pathlib import Path

from .ipc7351 import ROW_NAMES

NAME_COLUMNS = ("pin name", "pin description", "pin name/function", "pin/ball function")
BANK_COLUMNS = ("bank", "bank number")
EXTRA_COLUMNS = ("optional function(s)", "configuration function", "dedicated tx/rx channel", "dual function")
PACKAGE_RE = re.compile(r"^[a-z]{1,8}\d{1,4}(/[a-z]{1,8}\d{1,4})?(\s*\(\d+\))?$")
EMPTY = ("", "-", "na", "n/a")
POWER_RE = re.compile(r"^(GND|VSS|VCC|VDD|AVCC|AVDD|AVSS|AGND|DGND|DVDD|VBAT|MGTAVCC|MGTAVTT|MGTVCCAUX|MGTRREF_?GND)")
GROUND_RE = re.compile(r"^(GND|VSS|AGND|DGND|AVSS)")
INPUTS = {"TCK", "TMS", "TDI", "PROGRAM_B", "NCONFIG", "NCE", "CFGBVS", "PUDC_B", "POR_OVERRIDE", "JTAGEN",
          "M0", "M1", "M2", "MSEL0", "MSEL1", "MSEL2", "MSEL3", "MSEL4", "NSTATUS_IN", "DEV_CLRN", "DEV_OE"}
OUTPUTS = {"TDO", "NCEO"}
MAX_UNIT_PINS = 80


def _cells(line, mode):
    if mode == "tab":
        return [c.strip().strip('"').strip() for c in line.split("\t")]
    if mode == "csv":
        return [c.strip() for c in next(csv.reader(io.StringIO(line)))]
    return line.split()


def _norm(cell):
    return re.sub(r"\s+", " ", cell.strip().strip('"').lower()).replace(" / ", "/")


def _header(lines):
    for i, line in enumerate(lines):
        for mode in ("tab", "csv", "spaces"):
            if mode == "tab" and "\t" not in line or mode == "csv" and "," not in line:
                continue
            cells = [c.strip() for c in re.split(r"\s{2,}", line.strip())] if mode == "spaces" else _cells(line, mode)
            names = [_norm(c) for c in cells]
            if any(n in NAME_COLUMNS for n in names):
                return i, mode, names
    raise ValueError("No pin table header found (expected a 'Pin Name', 'Pin Name/Function' or 'Pin/Ball Function' column)")


def _natural(text):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text)]


def read(path, package=None):
    """Return (pins, info). Each pin: {ball, name, bank, nc}."""
    text = Path(path).read_text(encoding="utf-8", errors="replace").lstrip("﻿")
    lines = text.splitlines()
    start, mode, header = _header(lines)
    name_col = next(i for i, n in enumerate(header) if n in NAME_COLUMNS)
    bank_col = next((i for i, n in enumerate(header) if n in BANK_COLUMNS), None)
    extra_cols = [i for i, n in enumerate(header) if n in EXTRA_COLUMNS]
    nc_col = next((i for i, n in enumerate(header) if n == "no-connect"), None)
    packages = {re.sub(r"\s*\(\d+\)$", "", n).upper(): i for i, n in enumerate(header) if PACKAGE_RE.match(n)}
    if "pin" in header:
        ball_col, vendor = header.index("pin"), "AMD/Xilinx"
        title = next((m for m in (re.search(r"Device(?:/Package)?\s*:?\s+(\w+)", ln) for ln in lines[:start]) if m), None)
        found = title.group(1).upper() if title else Path(path).stem
        if package:
            raise ValueError("--package is for files with one column per package; this file lists one package")
    else:
        if not packages:
            raise ValueError("No package ball column found in the header")
        vendor = "Lattice" if "pin/ball function" in header else "Intel/Altera"
        if package is None and len(packages) == 1:
            package = next(iter(packages))
        key = next((k for k in packages if package and package.upper() in k.split("/")), None)
        if key is None:
            raise ValueError(f"Choose a package with --package: {', '.join(packages)}")
        ball_col, found = packages[key], key
    pins, seen = [], {}
    for line in lines[start + 1:]:
        if not line.strip():
            continue
        cells = _cells(line, mode)
        if mode == "spaces" and len(cells) != len(header):
            continue
        if len(cells) <= max(ball_col, name_col):
            continue
        ball, name = cells[ball_col].strip(), cells[name_col].strip()
        if ball.lower() in EMPTY or not name or name.lower() in EMPTY:
            continue
        if not re.fullmatch(r"[A-Za-z0-9]+", ball):
            continue
        extras = []
        for i in extra_cols:
            if i < len(cells) and cells[i].lower() not in EMPTY:
                extras += [e.strip() for e in cells[i].split(",") if e.strip()]
        full = "/".join(dict.fromkeys([name] + extras))
        full = re.sub(r"\s+", "", full)
        bank = cells[bank_col].strip() if bank_col is not None and bank_col < len(cells) else ""
        bank = "" if bank.lower() in EMPTY else bank
        nc = nc_col is not None and nc_col < len(cells) and cells[nc_col].upper() == "NC"
        if ball in seen:
            if seen[ball] != full:
                raise ValueError(f"Ball {ball} listed twice with different functions: {seen[ball]}, {full}")
            continue
        seen[ball] = full
        pins.append({"ball": ball, "name": full, "bank": bank, "nc": nc})
    if not pins:
        raise ValueError("The table has no pins for this package")
    counts = {}
    for p in pins:
        counts[p["name"]] = counts.get(p["name"], 0) + 1
    for p in pins:  # repeated plain I/O names (Intel "IO") get the ball appended so nets stay readable
        if counts[p["name"]] > 1 and pin_type(p["name"], p["nc"]) == "bidirectional":
            p["name"] = f"{p['name']}_{p['ball']}"
    return pins, {"vendor": vendor, "package": found, "file": Path(path).name}


def pin_type(name, nc=False):
    up = name.upper()
    base = re.sub(r"_\d+$", "", up.split("/")[0])
    if nc or base in ("NC", "DNU", "RSVD", "RESERVED"):
        return "no_connect"
    if base.startswith("IO") or re.match(r"^P[LRTB]\d+[A-D]$", base):
        return "bidirectional"
    if POWER_RE.match(base):
        return "power_in"
    if base in INPUTS or re.match(r"^(MGT\w*RX[PN]|MGT\w*REFCLK|PS_(CLK|POR_B|SRST_B))", base):
        return "input"
    if base in OUTPUTS or re.match(r"^MGT\w*TX[PN]", base):
        return "output"
    if re.match(r"^PS_(MIO|DDR_(DQ|DM|A\d|BA|CK|CS|RAS|CAS|WE|ODT|DRST|CKE|PAR|ALERT|ACT|BG))", base):
        return "bidirectional"
    return "passive"


def _chunks(members, size, stack):
    """Split a group into units of at most size visible pins (stacked power pins count once)."""
    chunks, current, names = [], [], set()
    for p, kind in members:
        key = p["name"] if stack and kind == "power_in" else id(p)
        if key not in names and len(names) == size:
            chunks.append(current)
            current, names = [], set()
        names.add(key)
        current.append((p, kind))
    return chunks + [current]


def to_pins(raw, max_unit_pins=MAX_UNIT_PINS, stack=True):
    """Spec pins grouped into symbol units: I/O banks, then configuration, then ground and no-connect."""
    groups = {}
    for p in raw:
        kind = pin_type(p["name"], p["nc"])
        ground = kind == "no_connect" or GROUND_RE.match(p["name"].upper())
        if ground or (kind == "power_in" and not p["bank"]):
            key = (2, "Power")
        elif p["bank"]:
            key = (0, f"Bank {p['bank']}")
        else:
            key = (1, "Config")
        groups.setdefault(key, []).append((p, kind))
    pins, units, unit = [], [], 0
    for key in sorted(groups, key=lambda k: (k[0], _natural(k[1]))):
        members = sorted(groups[key], key=lambda m: (m[1] != "power_in", _natural(m[0]["name"])))
        chunks = _chunks(members, max_unit_pins, stack)
        for n, part in enumerate(chunks, 1):
            unit += 1
            units.append((unit, key[1] + (f" ({n})" if len(chunks) > 1 else ""), len(part)))
            signals = [m for m in part if not (key[1] != "Power" and m[1] == "power_in")]
            half = (len(signals) + 1) // 2
            for p, kind in part:
                if key[1] == "Power":
                    side = "left" if kind == "power_in" and not GROUND_RE.match(p["name"].upper()) else "right"
                elif kind == "power_in":
                    side = "top"
                else:
                    side = "left" if signals.index((p, kind)) < half else "right"
                pins.append({"number": p["ball"], "name": p["name"], "type": kind, "side": side, "unit": unit})
    return pins, units


def ball_grid(balls):
    """Columns, rows and omit_balls (as rectangles) for JEDEC ball names; None for numbered pins."""
    index = {name: i for i, name in enumerate(ROW_NAMES)}
    cells = set()
    for ball in balls:
        m = re.fullmatch(r"([A-Z]{1,2})(\d{1,3})", ball.upper())
        if not m or m.group(1) not in index:
            return None
        cells.add((index[m.group(1)], int(m.group(2))))
    rows = max(r for r, _ in cells) + 1
    cols = max(c for _, c in cells)
    missing = {(r, c) for r in range(rows) for c in range(1, cols + 1)} - cells
    omit = []
    while missing:
        r, c = min(missing)
        c1 = c
        while (r, c1 + 1) in missing:
            c1 += 1
        r1 = r
        while all((r1 + 1, k) in missing for k in range(c, c1 + 1)):
            r1 += 1
        block = {(i, k) for i in range(r, r1 + 1) for k in range(c, c1 + 1)}
        missing -= block
        first, last = f"{ROW_NAMES[r]}{c}", f"{ROW_NAMES[r1]}{c1}"
        omit.append(first if first == last else f"{first}:{last}")
    return cols, rows, omit


def build_spec(path, package=None, base=None, part_id=None, max_unit_pins=MAX_UNIT_PINS):
    raw, info = read(path, package)
    stack = base.get("stack_power_pins", True) is True if base is not None else True
    pins, units = to_pins(raw, max_unit_pins, stack)
    grid = ball_grid([p["ball"] for p in raw])
    source = f"{info['file']} ({info['vendor']} pin table, package {info['package']}), imported by import-pinout"
    if base is not None:
        spec = dict(base)
        spec["pins"], spec["pin_source"] = pins, source
        spec.setdefault("stack_power_pins", True)
        ipc = spec.get("ipc")
        if grid and isinstance(ipc, dict) and ipc.get("family") == "bga":
            ipc.setdefault("columns", grid[0])
            ipc.setdefault("rows", grid[1])
            if grid[2]:
                ipc.setdefault("omit_balls", grid[2])
    else:
        ident = part_id or re.sub(r"[^A-Za-z0-9_.-]", "_", info["package"]) or "Part"
        spec = {"id": ident, "manufacturer": info["vendor"], "mpn": "TODO: exact orderable MPN", "reference": "U",
                "package": f"TODO: package name ({len(raw)} pins, {info['package']})", "pin_source": source,
                "land_source": "TODO: package drawing document, revision, page", "view": "board_top",
                "stack_power_pins": True, "pins": pins}
        if grid:
            spec["ipc"] = {"family": "bga", "density": "N", "pitch_mm": "TODO", "columns": grid[0], "rows": grid[1],
                           "body_x_mm": "TODO", "body_y_mm": "TODO", "height_mm": "TODO",
                           "ball_diameter_mm": "TODO", "standoff_mm": "TODO"}
            if grid[2]:
                spec["ipc"]["omit_balls"] = grid[2]
        else:
            spec["ipc"] = {"family": "TODO: gullwing or no_lead, see docs/15-generate-part.md"}
    return spec, info, units, grid, raw


def run(args):
    out = Path(args.output)
    if out.exists():
        raise ValueError(f"{out} already exists; choose a new --output")
    base = json.loads(Path(args.into).read_text(encoding="utf-8")) if args.into else None
    spec, info, units, grid, raw = build_spec(args.pinout, args.package, base, args.id, args.max_unit_pins)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    types = {}
    for p in spec["pins"]:
        types[p["type"]] = types.get(p["type"], 0) + 1
    print(f"{info['vendor']} {info['package']}: {len(raw)} pins written to {out}")
    print("Units: " + ", ".join(f"{u} {name} ({n})" for u, name, n in units))
    print("Types (from pin names, review them): " + ", ".join(f"{k} {v}" for k, v in sorted(types.items())))
    if grid:
        print(f"Ball grid {grid[0]} columns x {grid[1]} rows, {len(grid[2])} omitted block(s)")
    todo = [k for k, v in _flat(spec) if isinstance(v, str) and v.startswith("TODO")]
    if todo:
        print("Fill before generate-part: " + ", ".join(todo))
    return 0


def _flat(obj, prefix=""):
    for key, value in obj.items():
        if isinstance(value, dict):
            yield from _flat(value, f"{prefix}{key}.")
        elif key != "pins":
            yield f"{prefix}{key}", value


def add_command(sub):
    command = sub.add_parser("import-pinout", help="Read a vendor FPGA/MCU pin table into a generate-part spec")
    command.add_argument("pinout", help="Xilinx pkg.txt/.csv, Intel pin-out .txt or Lattice pinout .csv")
    command.add_argument("--output", required=True, help="New spec JSON file")
    command.add_argument("--package", help="Package column for multi-package files (Intel, Lattice), e.g. F256")
    command.add_argument("--into", help="Existing spec whose pins are replaced (its package dimensions are kept)")
    command.add_argument("--id", help="Symbol and library id for a new spec")
    command.add_argument("--max-unit-pins", type=int, default=MAX_UNIT_PINS, help="Split larger symbol units (default 80)")
