"""Build a reviewable KiCad library part: symbol, footprint and simplified STEP model.

Two land sources:
- "ipc": land pattern calculated to IPC-7351B from the toleranced package drawing;
- "pads": the manufacturer's recommended land pattern, transcribed pad by pad.
"""
import dataclasses
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

from . import footprint, ipc7351, step_model

PIN_TYPES = ("input", "output", "bidirectional", "tri_state", "passive", "power_in", "power_out",
             "open_collector", "open_emitter", "no_connect", "unspecified")
SIDES = ("left", "right", "top", "bottom")
COMMON = "id manufacturer mpn reference package land_source view"
OPTIONAL = "datasheet description footprint_name stack_power_pins"


def fields(obj, required, optional=""):
    if not isinstance(obj, dict) or not set(required.split()) <= set(obj) <= set(required.split()) | set(optional.split()):
        raise ValueError(f"Expected exactly these fields: {required}" + (f" (optional: {optional})" if optional else ""))


def string(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("Expected nonempty printable text")
    return json.dumps(value, ensure_ascii=False)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value):
        raise ValueError(f"Invalid library or terminal identifier: {value!r}")
    return value


def pair(value, positive=False):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("Expected two dimensions in mm")
    for n in value:
        if type(n) not in (int, float) or abs(n) > 10000 or not math.isfinite(n) or (positive and n <= 0):
            raise ValueError(f"Invalid dimension: {n}")
        if n != round(n, 6):
            raise ValueError("Dimensions must be representable in nanometres")
    return value


fmt = footprint.fmt


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Repeated JSON field: {key}")
        result[key] = value
    return result


def check_pins(pins):
    pin_ids = set()
    for p in pins:
        fields(p, "number name type side", "unit")
        num = identifier(p["number"])
        string(p["name"])
        if num in pin_ids or p["side"] not in SIDES:
            raise ValueError(f"Duplicate pin or invalid side at {num}")
        if p["type"] not in PIN_TYPES:
            raise ValueError(f"Unknown electrical type at {num}")
        if type(p.get("unit", 1)) is not int or not 1 <= p.get("unit", 1) <= 64:
            raise ValueError(f"unit at {num}: expected a whole number from 1 to 64")
        pin_ids.add(num)
    units = sorted({p.get("unit", 1) for p in pins})
    if units != list(range(1, len(units) + 1)):
        raise ValueError(f"Symbol units must be numbered 1..n without gaps, got {units}")
    return pin_ids


def check_copper(pads):
    """Raise on touching copper; return warnings for gaps below the solder-mask web minimum."""
    copper = [p for p in pads if p.kind != "paste"]
    close = []
    for i, a in enumerate(copper):
        # Integer nanometres so edge contact is caught at decimal pitches.
        ax, ay, aw, ah = (round(v * 1_000_000) for v in (a.x, a.y, a.w, a.h))
        for b in copper[i + 1:]:
            bx, by, bw, bh = (round(v * 1_000_000) for v in (b.x, b.y, b.w, b.h))
            gx, gy = 2 * abs(ax - bx) - aw - bw, 2 * abs(ay - by) - ah - bh
            if gx <= 0 and gy <= 0:
                raise ValueError(f"Touching or overlapping copper at pad {b.number or a.number}")
            gap = max(gx, gy) / 2_000_000 if (gx <= 0 or gy <= 0) else math.hypot(gx, gy) / 2_000_000
            if gap < ipc7351.MIN_PAD_GAP:
                close.append((round(gap, 3), a.number, b.number))
    if not close:
        return []
    close.sort()
    shown = ", ".join(f"{a}-{b} ({g} mm)" for g, a, b in close[:5])
    return [f"{len(close)} copper gap(s) below {ipc7351.MIN_PAD_GAP} mm, smallest: {shown}. "
            "Check the solder-mask web with your fabricator."]


def _slots(pins, stack):
    """Pin positions per side. With stack, repeated power_in names on one side share the first pin's place."""
    slots, first = [], {}
    count = dict.fromkeys(SIDES, 0)
    for p in pins:
        key = (p["side"], p["name"])
        if stack and p["type"] == "power_in" and key in first:
            slots.append((first[key], True))
            continue
        first[key] = count[p["side"]]
        slots.append((count[p["side"]], False))
        count[p["side"]] += 1
    return slots, count


def _unit_graphics(name, unit, pins, font, stack=False):
    """Rectangle and pins of one symbol unit; returns its lines and the rectangle's top edge."""
    slots, count = _slots(pins, stack)
    by_side = {side: [p for p in pins if p["side"] == side] for side in SIDES}
    lr = by_side["left"] + by_side["right"]
    longest = max([len(p["name"]) for p in lr] + [0])
    n_tb = max(count["top"], count["bottom"])
    half = max(5.08, math.ceil((longest + 2) * 1.27 / 2.54) * 2.54, (n_tb // 2 + 1) * 2.54)

    def vertical_room(side):
        names = [len(p["name"]) for p in by_side[side]]
        return math.ceil((max(names) + 1) * 1.27 / 2.54) * 2.54 if names else 0

    top = 2.54 + vertical_room("top")
    rows = max(count["left"], count["right"], 1)
    bottom = -2.54 * rows - vertical_room("bottom")
    lines = [f'  (symbol {json.dumps(f"{name}_{unit}_1")}',
             f'   (rectangle (start {fmt(-half)} {fmt(top)}) (end {fmt(half)} {fmt(bottom)})'
             ' (stroke (width 0.254) (type default)) (fill (type background)))']
    for p, (k, stacked) in zip(pins, slots):
        side = p["side"]
        if side in ("left", "right"):
            x, y, angle = (-half - 2.54, -2.54 * k, 0) if side == "left" else (half + 2.54, -2.54 * k, 180)
        else:
            x = (k - count[side] // 2) * 2.54
            y, angle = (top + 2.54, 270) if side == "top" else (bottom - 2.54, 90)
        # KLC stacking: one visible power input, the rest passive and hidden at the same point.
        kind, hide = ("passive", " hide") if stacked else (p["type"], "")
        lines.append(f'   (pin {kind} line (at {fmt(x)} {fmt(y)} {angle}) (length 2.54){hide}'
                     f' (name {string(p["name"])} {font}) (number {string(p["number"])} {font}))')
    lines.append('  )')
    return lines, top + (2.54 if by_side["top"] else 0)


def render_symbol(s, name, footprint_ref):
    font = '(effects (font (size 1.27 1.27)))'
    hidden = '(effects (font (size 1.27 1.27)) (hide yes))'
    units = {}
    for p in s["pins"]:
        units.setdefault(p.get("unit", 1), []).append(p)
    graphics, label_y = [], 0
    for unit in sorted(units):
        lines, top = _unit_graphics(name, unit, units[unit], font, s.get("stack_power_pins") is True)
        graphics += lines
        label_y = max(label_y, top)  # fields are shared: keep them above the tallest unit
    sym = ['(kicad_symbol_lib (version 20231120) (generator "kicad_checker") (generator_version "1")',
           f' (symbol {json.dumps(name)} (in_bom yes) (on_board yes)']
    props = [("Reference", s["reference"], font), ("Value", s["mpn"], font), ("Footprint", footprint_ref, hidden),
             ("Datasheet", s.get("datasheet", "~"), hidden), ("Description", s.get("description", s["package"]), hidden),
             ("Manufacturer", s["manufacturer"], hidden), ("MPN", s["mpn"], hidden)]
    for i, (key, value, effect) in enumerate(props):
        y = label_y + (2 - i) * 2.54 if i < 2 else label_y
        sym.append(f'  (property "{key}" {string(value)} (at 0 {fmt(y)} 0) {effect})')
    sym += graphics
    sym.append(' ))')
    return "\n".join(sym) + "\n"


def _moved(pad, dx, dy):
    if not dx and not dy:
        return pad
    return dataclasses.replace(pad, x=round(pad.x + dx, 6), y=round(pad.y + dy, 6))


def _manual_pads(s):
    width, height = pair(s["body_mm"], positive=True)
    pads, seen = [], set()
    for p in s["pads"]:
        fields(p, "number center_mm size_mm")
        num = identifier(p["number"])
        x, y = pair(p["center_mm"])
        w, h = pair(p["size_mm"], positive=True)
        if num in seen:
            raise ValueError(f"Repeated pad {num}")
        seen.add(num)
        pads.append(ipc7351.Pad(num, x, y, w, h))
    height_mm = s.get("height_mm")
    if height_mm is not None and (type(height_mm) not in (int, float) or not 0 < height_mm < 100):
        raise ValueError("height_mm: expected the maximum package height in mm")
    return pads, (width, height), height_mm


def _model_dir(library, model_dir, model_var, notes, warnings):
    """Folder written into the footprint's (model ...) path."""
    if model_dir and model_var:
        raise ValueError("Give --model-dir or --model-var, not both")
    if model_var:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", model_var):
            raise ValueError(f"--model-var: {model_var!r} is not a valid KiCad path variable name")
        return f"${{{model_var}}}/{library}.3dshapes"
    if model_dir:
        if "${" not in model_dir and (model_dir.startswith(("/", "~", "\\")) or re.match(r"[A-Za-z]:[\\/]", model_dir)):
            warnings.append(f"3D model path {model_dir} is absolute: it resolves only on this computer. "
                            "Use a KiCad path variable (--model-var) for a library other people use.")
        return model_dir
    notes.append("3D model path uses ${KIPRJMOD}: correct when the library lives in the project folder. "
                 "For a shared library, regenerate with --model-var <VAR> (a variable set in KiCad's "
                 "Configure Paths) and copy the .3dshapes folder there.")
    return f"${{KIPRJMOD}}/{library}.3dshapes"


def build(s, library=None, model_dir=None, model_var=None):
    """Validate a spec and return {relative path: text} plus the review notes."""
    ipc_mode = "ipc" in s
    if ipc_mode:
        fields(s, COMMON + " ipc", OPTIONAL + " pins pin_source")
        if "pins" in s and "pin_source" not in s:
            raise ValueError("pin_source is required with pins")
    else:
        fields(s, COMMON + " pin_source body_mm pins pads", OPTIONAL + " height_mm")
    name = identifier(s["id"])
    for key in ("manufacturer", "mpn", "package", "land_source", "pin_source", "datasheet", "description"):
        if key in s:
            string(s[key])
    if not isinstance(s.get("stack_power_pins", False), bool):
        raise ValueError("stack_power_pins: expected true or false")
    if s["view"] != "board_top" or not isinstance(s["reference"], str) or not re.fullmatch("[A-Z]+", s["reference"]):
        raise ValueError("Expected board_top view and a reference prefix such as U or J")
    if "pins" in s and (not isinstance(s["pins"], list) or not s["pins"]):
        raise ValueError("Provide a nonempty pins array")
    if not ipc_mode and (not isinstance(s["pads"], list) or not s["pads"]):
        raise ValueError("Provide nonempty pins and pads arrays")

    notes, warnings, rows = [], [], []
    if ipc_mode:
        land = ipc7351.calculate(s["ipc"], s["reference"])
        pads, body, polarized, courtyard = land.pads, land.body, land.polarized, land.courtyard
        # Footprint coordinates: KLC puts the origin of through-hole parts on pin 1.
        ox, oy = land.origin
        pads = [_moved(p, -ox, -oy) for p in pads]
        body_center = (land.body_center[0] - ox, land.body_center[1] - oy)
        shift = (-ox, -oy)
        fp_name = identifier(s.get("footprint_name", land.name))
        notes += land.notes
        warnings += land.warnings
        rows = land.rows
        boxes = step_model.package_boxes(land)
        descr_kind = (f"IPC-7251 through-hole land, level {'CBA'[ipc7351.DENSITIES[s['ipc'].get('density', 'N')]]}"
                      if s["ipc"]["family"] == "tht" else
                      f"IPC-7351B {s['ipc']['family']} land, density {s['ipc'].get('density', 'N')}")
    else:
        pads, body, height_mm = _manual_pads(s)
        body_center, shift = (0.0, 0.0), (0.0, 0.0)
        polarized, courtyard = s["reference"] not in ("R", "C", "L", "FB"), 0.25
        fp_name = identifier(s.get("footprint_name", name))
        boxes = step_model.body_box(*body, height_mm) if height_mm else None
        descr_kind = "manufacturer recommended land"
        if not boxes:
            notes.append("No height_mm given: no 3D model written.")

    warnings += check_copper(pads)
    pad_ids = {p.number for p in pads if p.kind != "paste"}
    if "pins" in s:
        pin_ids = check_pins(s["pins"])
        if pin_ids != pad_ids:
            raise ValueError(f"Pin/pad mismatch: pins only {sorted(pin_ids-pad_ids)}, pads only {sorted(pad_ids-pin_ids)}")

    library = identifier(library or name)
    model_dir = _model_dir(library, model_dir, model_var, notes, warnings)
    model_path = f"{model_dir.rstrip('/')}/{fp_name}.step" if boxes else None
    descr = f"{s['package']}, {descr_kind} ({s['land_source']})"
    if "datasheet" in s:
        descr += f", {s['datasheet']}"
    fp_text, courtyard_box, fp_notes = footprint.render(fp_name, pads, body, courtyard, polarized, descr,
                                                         f"{s['package']} {s['mpn']}", model_path, rect_pads=not ipc_mode,
                                                         body_center=body_center)
    notes += fp_notes
    files = {f"{library}.pretty/{fp_name}.kicad_mod": fp_text}
    if boxes:
        files[f"{library}.3dshapes/{fp_name}.step"] = step_model.write_step(fp_name, boxes, shift)
    if "pins" in s:
        files[f"{library}.kicad_sym"] = render_symbol(s, name, f"{library}:{fp_name}")
    files["source-spec.json"] = json.dumps(s, indent=2, ensure_ascii=False) + "\n"
    files["review.md"] = _review(s, library, fp_name, pads, rows, courtyard_box, notes, warnings, model_path)
    return files, notes, warnings


def _dim(d):
    return f"{fmt(d.lo)} .. {fmt(d.hi)}" if d.hi != d.lo else fmt(d.lo)


def _review(s, library, fp_name, pads, rows, courtyard_box, notes, warnings, model_path):
    lines = [f"# Library part review: {s['id']}", "",
             f"- Part: {s['manufacturer']} {s['mpn']}, {s['package']}",
             f"- Footprint: `{library}:{fp_name}`" + (f", 3D model `{model_path}`" if model_path else ", no 3D model"),
             f"- Land source: {s['land_source']}"]
    if "pin_source" in s:
        lines.append(f"- Pin source: {s['pin_source']}")
    if rows and "ball" in rows[0]:
        r = rows[0]
        lines += ["", "## IPC-7352 ball land", "",
                  "| Array | Ball diameter | Ball type | Land = ball nominal x (1 + ratio) | Land | Omitted balls |",
                  "| --- | --- | --- | --- | --- | --- |",
                  f"| {r['axis']} | {_dim(r['ball'])} (nominal {fmt(r['ball'].nom)}) | {r['ball_type']} | "
                  f"{r['ratio']:+.2f} | {fmt(r['pad'])} | {r['omitted']} |", "",
                  "Pads are non-solder-mask-defined (NSMD): the board's mask expansion applies. "
                  "Ball A1 is top-left in the board top view; datasheet bottom views show it top-right."]
    elif rows and "hole" in rows[0]:
        r = rows[0]
        lines += ["", "## Through-hole land (IPC-2222 / IPC-7251)", "",
                  "| Array | Lead | Level | Hole = lead max + allowance | Land = hole + 2 x 0.05 ring + fab allowance | Land used |",
                  "| --- | --- | --- | --- | --- | --- |",
                  f"| {r['axis']} | {r['lead']} | {r['level']} | {fmt(r['hole'])} (+{r['hole_allowance']}) | "
                  f"{fmt(r['pad_ipc'])} (+{r['fab_allowance']}) | {fmt(r['pad'])} |", "",
                  "The hole is the finished (plated) diameter. Origin is pin 1 (KiCad library convention); "
                  "pin 1 has a square land."]
    elif rows:
        lines += ["", "## IPC-7351B calculation", "",
                  f"F (fabrication) = {ipc7351.FABRICATION_TOL} mm, P (placement) = {ipc7351.PLACEMENT_TOL} mm. "
                  "Z = outer land edge to edge, G = inner, X = land width.", "",
                  "| Axis | L (span) | T (terminal) | W (width) | Goals toe/heel/side | Z | G | X | Table |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            lines.append(f"| {r['axis']} | {_dim(r['L'])} | {_dim(r['T'])} | {_dim(r['W'])} | "
                         f"{r['toe']}/{r['heel']}/{r['side']} | {fmt(r['Z'])} ({r['Z_raw']:.3f}) | "
                         f"{fmt(r['G'])} ({r['G_raw']:.3f}) | {fmt(r['X'])} ({r['X_raw']:.3f}) | {r['table']['ref']} |")
    copper = [p for p in pads if p.kind != "paste"]
    sizes = sorted({(p.w, p.h) for p in copper if p.kind in ("smd", "ball", "tht")})
    lines += ["", "## Result", "",
              f"- {len(copper)} copper pads; terminal land sizes {', '.join(f'{fmt(w)} x {fmt(h)}' for w, h in sizes)} mm",
              next((f"- Pad {p.number} at ({fmt(p.x)}, {fmt(p.y)})" for p in copper if p.number in ("1", "A1")),
                   "- No pad numbered 1 or A1"),
              "- Courtyard {} x {} mm".format(fmt(courtyard_box[2] - courtyard_box[0]), fmt(courtyard_box[3] - courtyard_box[1]))]
    for p in copper:
        if p.kind in ("ep", "tab"):
            paste = sum(q.w * q.h for q in pads if q.kind == "paste"
                        and abs(q.x - p.x) <= p.w / 2 and abs(q.y - p.y) <= p.h / 2)
            label = "Exposed pad" if p.kind == "ep" else "Tab"
            lines.append(f"- {label} {p.number}: {fmt(p.w)} x {fmt(p.h)} mm at ({fmt(p.x)}, {fmt(p.y)}), "
                         f"paste coverage {paste / (p.w * p.h):.0%}")
    drills = sorted({(p.drill, p.w) for p in copper if p.kind == "tht"})
    if drills:
        lines.append("- Holes (finished, plated) / pad diameters: "
                     + ", ".join(f"{fmt(d)} / {fmt(w)} mm" for d, w in drills))
    lines += ["", "## Warnings", ""] + ([f"- {w}" for w in warnings] or ["- None"])
    lines += ["", "## Notes", ""] + ([f"- {n}" for n in notes] or ["- None"])
    lines += ["", "## Before release, the engineer checks", "",
              "- [ ] Terminal 1 position and numbering direction against the package drawing (top view).",
              "- [ ] Every dimension above against the cited drawing, including units and min/max columns.",
              "- [ ] Against the manufacturer's recommended land pattern, where one exists: it wins for thermal,"
              " high-current and fine-pitch parts.",
              "- [ ] Exposed-pad paste coverage and thermal vias for the board's assembly process.",
              "- [ ] Symbol pin numbers, names and electrical types against the pin table.",
              "- [ ] The 3D model is a simplified box model for fit and clearance, not a vendor model.", ""]
    if any(p.kind == "tht" for p in copper):
        lines.insert(-1, "- [ ] Hole sizes against your fabricator's drill list and the connector maker's recommended hole.")
    if any(p.kind == "tab" for p in copper):
        lines.insert(-1, "- [ ] Tab land, paste windows and thermal vias against the manufacturer's recommended land.")
    return "\n".join(lines)


def generate(spec, output, library=None, model_dir=None, preview=False, model_var=None):
    s = json.loads(Path(spec).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    files, notes, warnings = build(s, library, model_dir, model_var)
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    try:
        for rel, text in files.items():
            path = out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    except OSError:
        shutil.rmtree(out)
        raise
    print(f"Draft library part written to {out}")
    for w in warnings:
        print(f"Warning: {w}")
    for n in notes:
        print(f"Note: {n}")
    if preview:
        return _preview(out, files)
    return 0


def _preview(out, files):
    """Render SVG previews with kicad-cli; a parse failure means KiCad rejects the file."""
    from refplane.cli import find_kicad_cli
    cli = find_kicad_cli(None)
    if not cli:
        print("kicad-cli not found (set KICAD_CLI): previews skipped")
        return 0
    status = 0
    for rel in files:
        if rel.endswith(".kicad_mod"):
            cmd = [cli, "fp", "export", "svg", str(out / Path(rel).parent), "-o", str(out / "preview")]
        elif rel.endswith(".kicad_sym"):
            cmd = [cli, "sym", "export", "svg", str(out / rel), "-o", str(out / "preview")]
        else:
            continue
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            print(f"kicad-cli could not read {rel}: {(r.stderr or r.stdout).strip()[:300]}")
            status = 1
    if status == 0:
        print(f"KiCad read the symbol and footprint; previews in {out / 'preview'}")
    return status
