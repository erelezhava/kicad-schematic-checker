"""KiCad footprint text (format 20240108) with fab, silkscreen and courtyard per KLC defaults."""
import json
import math

SILK_W, FAB_W, CRTYD_W = 0.12, 0.1, 0.05
SILK_PAD_CLEARANCE, SILK_FAB_OFFSET, SILK_MIN_LENGTH = 0.2, 0.11, 0.2
COURTYARD_GRID = 0.01


def fmt(value):
    return f"{round(value, 6) + 0.0:.6f}".rstrip("0").rstrip(".")


def quote(text):
    return json.dumps(text, ensure_ascii=False)


def _floor(value, base):
    return round(math.floor(round(value / base, 9)) * base, 6)


def _ceil(value, base):
    return round(math.ceil(round(value / base, 9)) * base, 6)


def _rratio(w, h, max_radius=0.25, ratio=0.25):
    return round(min(ratio, max_radius / min(w, h)), 4)


def _clip(segment, keepouts):
    """Split an axis-aligned segment ((x0, y0), (x1, y1)) around rectangles (x0, y0, x1, y1)."""
    (ax, ay), (bx, by) = segment
    horizontal = ay == by
    lo, hi = (min(ax, bx), max(ax, bx)) if horizontal else (min(ay, by), max(ay, by))
    fixed = ay if horizontal else ax
    pieces = [(lo, hi)]
    for x0, y0, x1, y1 in keepouts:
        c0, c1, f0, f1 = (x0, x1, y0, y1) if horizontal else (y0, y1, x0, x1)
        if not f0 < fixed < f1:
            continue
        pieces = [p for a, b in pieces for p in ((a, min(b, c0)), (max(a, c1), b)) if p[1] - p[0] > 1e-9]
    out = []
    for a, b in pieces:
        if b - a >= SILK_MIN_LENGTH:
            out.append(((a, fixed), (b, fixed)) if horizontal else ((fixed, a), (fixed, b)))
    return out


def _line(a, b, width, layer):
    return (f'  (fp_line (start {fmt(a[0])} {fmt(a[1])}) (end {fmt(b[0])} {fmt(b[1])})'
            f' (stroke (width {width}) (type solid)) (layer "{layer}"))')


def _poly(points, layer, fill=True):
    pts = " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in points)
    return f'  (fp_poly (pts {pts}) (stroke (width {SILK_W}) (type solid)) (fill {"solid" if fill else "none"}) (layer "{layer}"))'


def _pin1_marker(pad, keepouts, centre=(0.0, 0.0)):
    """Filled triangle beside pad 1 on its outer side, pointing at the pad; None when it would touch copper."""
    gap, depth, half = SILK_PAD_CLEARANCE + SILK_W / 2, 0.33, 0.24
    rx, ry = pad.x - centre[0], pad.y - centre[1]
    if pad.side in ("left", "right") or (not pad.side and abs(rx) >= abs(ry)):
        s = -1 if (pad.side == "left" or (pad.side != "right" and rx < 0)) else 1
        tip_x = pad.x + s * (pad.w / 2 + gap)
        points = [(tip_x, pad.y), (tip_x + s * depth, pad.y - half), (tip_x + s * depth, pad.y + half)]
    else:
        s = -1 if (pad.side == "top" or (pad.side != "bottom" and ry < 0)) else 1
        tip_y = pad.y + s * (pad.h / 2 + gap)
        points = [(pad.x, tip_y), (pad.x - half, tip_y + s * depth), (pad.x + half, tip_y + s * depth)]
    return points if _clear(points, keepouts) else None


def _corner_marker(sx, sy, centre=(0.0, 0.0)):
    """Filled triangle outside the top-left silkscreen corner, pointing at it (45 degrees)."""
    gap, depth, half = SILK_W + 0.05, 0.4, 0.25
    tip = (centre[0] - sx - gap, centre[1] - sy - gap)
    base = (tip[0] - depth / math.sqrt(2), tip[1] - depth / math.sqrt(2))
    dx = half / math.sqrt(2)
    return [tip, (base[0] + dx, base[1] - dx), (base[0] - dx, base[1] + dx)]


def _clear(points, keepouts):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    for x0, y0, x1, y1 in keepouts:
        if min(xs) < x1 and max(xs) > x0 and min(ys) < y1 and max(ys) > y0:
            return False
    return True


def render(name, pads, body, courtyard_excess, pin1, descr, tags, model_path=None, rect_pads=False,
           body_center=(0.0, 0.0)):
    """pads: objects with number, x, y, w, h, kind ('smd' | 'ep' | 'tab' | 'ball' | 'tht' | 'paste'),
    side and (tht) drill. body_center is the package body centre in footprint coordinates."""
    bx, by = body
    cx, cy = body_center
    tht = any(p.kind == "tht" for p in pads)
    copper = [p for p in pads if p.kind != "paste"]
    out = [f'(footprint {quote(name)} (version 20240108) (generator "kicad_checker") (generator_version "1")',
           ' (layer "F.Cu")', f' (descr {quote(descr)})', f' (tags {quote(tags)})']

    x0 = min([cx - bx / 2] + [p.x - p.w / 2 for p in copper]) - courtyard_excess
    x1 = max([cx + bx / 2] + [p.x + p.w / 2 for p in copper]) + courtyard_excess
    y0 = min([cy - by / 2] + [p.y - p.h / 2 for p in copper]) - courtyard_excess
    y1 = max([cy + by / 2] + [p.y + p.h / 2 for p in copper]) + courtyard_excess
    cx0, cy0, cx1, cy1 = _floor(x0, COURTYARD_GRID), _floor(y0, COURTYARD_GRID), _ceil(x1, COURTYARD_GRID), _ceil(y1, COURTYARD_GRID)

    text = '(effects (font (size 1 1) (thickness 0.15)))'
    out.append(f' (property "Reference" "REF**" (at {fmt(cx)} {fmt(cy0 - 0.7)} 0) (layer "F.SilkS") {text})')
    out.append(f' (property "Value" {quote(name)} (at {fmt(cx)} {fmt(cy1 + 0.7)} 0) (layer "F.Fab") {text})')
    for key in ("Footprint", "Datasheet", "Description"):
        value = descr if key == "Description" else ""
        out.append(f' (property "{key}" {quote(value)} (at 0 0 0) (layer "F.Fab") (hide yes) {text})')
    out.append(' (attr through_hole)' if tht else ' (attr smd)')

    # Fabrication outline with a pin-1 bevel.
    bevel = min(1.0, 0.25 * min(bx, by)) if pin1 else 0
    fab = [(cx - bx / 2 + bevel, cy - by / 2), (cx + bx / 2, cy - by / 2), (cx + bx / 2, cy + by / 2),
           (cx - bx / 2, cy + by / 2), (cx - bx / 2, cy - by / 2 + bevel)]
    for i in range(len(fab)):
        a, b = fab[i], fab[(i + 1) % len(fab)]
        if a != b:
            out.append(_line(a, b, FAB_W, "F.Fab"))

    # Silkscreen: the body outline pushed out by the fab offset, kept clear of copper.
    keep = SILK_PAD_CLEARANCE + SILK_W / 2
    keepouts = [(p.x - p.w / 2 - keep, p.y - p.h / 2 - keep, p.x + p.w / 2 + keep, p.y + p.h / 2 + keep) for p in copper]
    sx, sy = bx / 2 + SILK_FAB_OFFSET, by / 2 + SILK_FAB_OFFSET
    corners = [(cx - sx, cy - sy), (cx + sx, cy - sy), (cx + sx, cy + sy), (cx - sx, cy + sy)]
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    for edge in edges:
        out.extend(_line(a, b, SILK_W, "F.SilkS") for a, b in _clip(edge, keepouts))
    marker = None
    if pin1:
        first = next((p for p in copper if p.number in ("1", "A1")), None)
        marker = first and _pin1_marker(first, keepouts, body_center)
        if not marker or any(abs(x - cx) < bx / 2 and abs(y - cy) < by / 2 for x, y in marker):
            corner = _corner_marker(sx, sy, body_center)
            marker = corner if _clear(corner, keepouts) else None
        if marker:
            out.append(_poly(marker, "F.SilkS"))

    out.append(f'  (fp_rect (start {fmt(cx0)} {fmt(cy0)}) (end {fmt(cx1)} {fmt(cy1)})'
               f' (stroke (width {CRTYD_W}) (type solid)) (fill none) (layer "F.CrtYd"))')
    size = max(0.25, min(1.0, round(min(bx, by) * 0.3, 2)))
    out.append(f'  (fp_text user "${{REFERENCE}}" (at {fmt(cx)} {fmt(cy)} 0) (layer "F.Fab")'
               f' (effects (font (size {fmt(size)} {fmt(size)}) (thickness {fmt(size * 0.15)}))))')

    for p in pads:
        at, size_ = f"(at {fmt(p.x)} {fmt(p.y)})", f"(size {fmt(p.w)} {fmt(p.h)})"
        if p.kind == "tht":
            shape = "rect" if p.number in ("1", "A1") else "circle"
            out.append(f' (pad {quote(p.number)} thru_hole {shape} {at} {size_} (drill {fmt(p.drill)})'
                       ' (layers "*.Cu" "*.Mask"))')
        elif p.kind in ("ep", "tab"):
            out.append(f' (pad {quote(p.number)} smd rect {at} {size_} (property pad_prop_heatsink)'
                       ' (layers "F.Cu" "F.Mask") (zone_connect 2))')
        elif p.kind == "ball":
            out.append(f' (pad {quote(p.number)} smd circle {at} {size_} (property pad_prop_bga)'
                       ' (layers "F.Cu" "F.Paste" "F.Mask"))')
        elif p.kind == "paste":
            out.append(f' (pad "" smd roundrect {at} {size_} (layers "F.Paste") (roundrect_rratio {_rratio(p.w, p.h)}))')
        elif rect_pads:
            out.append(f' (pad {quote(p.number)} smd rect {at} {size_} (layers "F.Cu" "F.Paste" "F.Mask"))')
        else:
            out.append(f' (pad {quote(p.number)} smd roundrect {at} {size_} (layers "F.Cu" "F.Paste" "F.Mask")'
                       f' (roundrect_rratio {_rratio(p.w, p.h)}))')
    if model_path:
        out.append(f' (model {quote(model_path)} (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))')
    out.append(')')
    notes = [] if not pin1 or marker else ["No room for a silkscreen pin-1 marker; mark pin 1 by hand."]
    return "\n".join(out) + "\n", (cx0, cy0, cx1, cy1), notes
