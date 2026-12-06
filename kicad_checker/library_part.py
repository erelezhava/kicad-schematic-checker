"""Build a reviewable KiCad library pair from an explicit manufacturer drawing transcription."""
import json
import math
import re
import shutil
from pathlib import Path


def fields(obj, required):
    if not isinstance(obj, dict) or set(obj) != set(required.split()):
        raise ValueError(f"Expected exactly these fields: {required}")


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


def fmt(value):
    return f"{value:.6f}".rstrip("0").rstrip(".")


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Repeated JSON field: {key}")
        result[key] = value
    return result


def render(s):
    fields(s, "id manufacturer mpn reference package pin_source land_source view body_mm pins pads")
    name = identifier(s["id"])
    for key in ("manufacturer", "mpn", "package", "pin_source", "land_source"):
        string(s[key])
    if s["view"] != "board_top" or not re.fullmatch("[A-Z]+", s["reference"]):
        raise ValueError("Expected board_top view and a reference prefix such as U or J")
    width, height = pair(s["body_mm"], positive=True)
    if not all(isinstance(s[k], list) and s[k] for k in ("pins", "pads")):
        raise ValueError("Provide nonempty pins and pads arrays")
    pin_ids = set()
    side_counts = {"left": 0, "right": 0}
    longest = 0
    for p in s["pins"]:
        fields(p, "number name type side")
        num = identifier(p["number"])
        string(p["name"])
        if num in pin_ids or p["side"] not in side_counts:
            raise ValueError(f"Duplicate pin or invalid side at {num}")
        if p["type"] not in ("input", "output", "bidirectional", "tri_state", "passive", "power_in",
                             "power_out", "open_collector", "open_emitter", "no_connect", "unspecified"):
            raise ValueError(f"Unknown electrical type at {num}")
        pin_ids.add(num)
        longest = max(longest, len(p["name"]))
        side_counts[p["side"]] += 1

    half = max(5.08, math.ceil((longest + 2) * 1.27 / 2.54) * 2.54)
    top = 2.54
    bottom = -2.54 * max(side_counts.values())
    font = '(effects (font (size 1.27 1.27)))'
    sym = ['(kicad_symbol_lib (version 20231120) (generator kicad_checker)', f' (symbol "{name}" (in_bom yes) (on_board yes)']
    props = {"Reference": s["reference"], "Value": s["mpn"], "Footprint": f"{name}:{name}",
             "Manufacturer": s["manufacturer"], "MPN": s["mpn"]}
    for i, (key, value) in enumerate(props.items()):
        effect = font if i < 2 else '(effects (font (size 1.27 1.27)) (hide yes))'
        sym.append(f'  (property "{key}" {string(value)} (at 0 {fmt(top + (2-i)*2.54)} 0) {effect})')
    sym.extend([f'  (symbol "{name}_0_1" (rectangle (start {fmt(-half)} {top}) (end {fmt(half)} {fmt(bottom)})',
                '    (stroke (width 0.254) (type default)) (fill (type background))))', f'  (symbol "{name}_1_1"'])
    rows = {"left": 0, "right": 0}
    for p in s["pins"]:
        side = p["side"]
        x, angle = (-half-2.54, 0) if side == "left" else (half+2.54, 180)
        sym.append(f'   (pin {p["type"]} line (at {fmt(x)} {fmt(-2.54*rows[side])} {angle}) (length 2.54)'
                   f' (name {string(p["name"])} {font}) (number {string(p["number"])} {font}))')
        rows[side] += 1
    sym.append('  )))')

    fp = [f'(footprint "{name}" (version 20240108) (generator kicad_checker) (layer "F.Cu") (attr smd)',
          f' (fp_rect (start {fmt(-width/2)} {fmt(-height/2)}) (end {fmt(width/2)} {fmt(height/2)})'
          ' (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))']
    pad_ids = set()
    boxes = []
    for p in s["pads"]:
        fields(p, "number center_mm size_mm")
        num = identifier(p["number"])
        x, y = pair(p["center_mm"])
        w, h = pair(p["size_mm"], positive=True)
        if num in pad_ids:
            raise ValueError(f"Repeated pad {num}")
        # Compare integer nanometres so edge contact is caught at decimal pitches.
        cx, cy, dw, dh = (round(v * 1_000_000) for v in (x, y, w, h))
        for px, py, pw, ph in boxes:
            if 2 * abs(cx - px) <= dw + pw and 2 * abs(cy - py) <= dh + ph:
                raise ValueError(f"Touching or overlapping copper at pad {num}")
        boxes.append((cx, cy, dw, dh))
        pad_ids.add(num)
        fp.append(f' (pad "{num}" smd rect (at {fmt(x)} {fmt(y)}) (size {fmt(w)} {fmt(h)})'
                  ' (layers "F.Cu" "F.Paste" "F.Mask"))')
    if pin_ids != pad_ids:
        raise ValueError(f"Pin/pad mismatch: pins only {sorted(pin_ids-pad_ids)}, pads only {sorted(pad_ids-pin_ids)}")
    fp.append(')')
    return "\n".join(sym) + "\n", "\n".join(fp) + "\n"


def generate(spec, output):
    s = json.loads(Path(spec).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    sym, fp = render(s)
    name = s["id"]
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    try:
        lib = out / (name + ".pretty")
        lib.mkdir()
        (lib / (name + ".kicad_mod")).write_text(fp, encoding="utf-8")
        (out / (name + ".kicad_sym")).write_text(sym, encoding="utf-8")
        (out / "source-spec.json").write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        shutil.rmtree(out)
        raise
    print(f"Draft symbol and footprint written to {out}")
