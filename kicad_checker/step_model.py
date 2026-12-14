"""Simplified STEP (AP214) package models built from coloured boxes and faceted balls.

The model uses KiCad's 3D convention: millimetres, X right, Y up (board-top view), Z up from
the board surface, origin at the footprint origin. Footprint Y points down, so it is negated.
"""
import math
import os
import time

BODY = (0.15, 0.15, 0.15)
METAL = (0.82, 0.82, 0.78)
CERAMIC = (0.78, 0.66, 0.48)
MARK = (0.85, 0.85, 0.85)


class _Writer:
    def __init__(self):
        self.lines = []
        self.cache = {}

    def add(self, text):
        self.lines.append(text)
        return len(self.lines)

    def shared(self, text):
        """Entities with identical text are written once (points, directions, styles)."""
        if text not in self.cache:
            self.cache[text] = self.add(text)
        return self.cache[text]

    def point(self, x, y, z):
        return self.shared(f"CARTESIAN_POINT('',({_f(x)},{_f(y)},{_f(z)}))")

    def direction(self, x, y, z):
        return self.shared(f"DIRECTION('',({_f(x)},{_f(y)},{_f(z)}))")

    def axis(self, origin, normal, ref):
        return self.add(f"AXIS2_PLACEMENT_3D('',#{self.point(*origin)},#{self.direction(*normal)},#{self.direction(*ref)})")


def _f(v):
    """STEP real: always has a decimal point, e.g. 1. or -0.25."""
    return f"{round(v, 6) + 0.0:.6f}".rstrip("0")


def _refs(items):
    return "(" + ",".join(f"#{i}" for i in items) + ")"


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    return [c / length for c in v], length


def _identity(v):
    return v


def _prism(w, polygon, z0, z1, frame=_identity, offset=(0.0, 0.0, 0.0)):
    """Solid extruded from a simple polygon given counter-clockwise in its local XY plane.

    frame maps local vectors to STEP vectors and must be a proper rotation (determinant +1), so
    face orientation is kept; offset is added to every point after the rotation.
    """
    n = len(polygon)
    corners = [(x, y, z0) for x, y in polygon] + [(x, y, z1) for x, y in polygon]

    def place(c):
        v = frame(c)
        return (v[0] + offset[0], v[1] + offset[1], v[2] + offset[2])

    placed = [place(c) for c in corners]
    vertices = [w.add(f"VERTEX_POINT('',#{w.point(*c)})") for c in placed]
    edges = {}

    def edge(a, b):
        if (b, a) in edges:
            return edges[(b, a)], ".F."
        if (a, b) not in edges:
            pa, pb = placed[a], placed[b]
            unit, length = _unit([pb[i] - pa[i] for i in range(3)])
            vector = w.add(f"VECTOR('',#{w.direction(*unit)},{_f(length)})")
            line = w.add(f"LINE('',#{w.point(*pa)},#{vector})")
            edges[(a, b)] = w.add(f"EDGE_CURVE('',#{vertices[a]},#{vertices[b]},#{line},.T.)")
        return edges[(a, b)], ".T."

    # Loops run counter-clockwise seen from outside the solid.
    loops = [(list(range(n - 1, -1, -1)), (0, 0, -1), (1, 0, 0)), (list(range(n, 2 * n)), (0, 0, 1), (1, 0, 0))]
    for i in range(n):
        j = (i + 1) % n
        (dx, dy), _ = _unit([polygon[j][0] - polygon[i][0], polygon[j][1] - polygon[i][1]])
        loops.append(([i, j, n + j, n + i], (dy, -dx, 0), (dx, dy, 0)))
    faces = []
    for loop, normal, ref in loops:
        oriented = []
        for k in range(len(loop)):
            e, sense = edge(loop[k], loop[(k + 1) % len(loop)])
            oriented.append(w.add(f"ORIENTED_EDGE('',*,*,#{e},{sense})"))
        edge_loop = w.add(f"EDGE_LOOP('',{_refs(oriented)})")
        bound = w.add(f"FACE_OUTER_BOUND('',#{edge_loop},.T.)")
        plane = w.add(f"PLANE('',#{w.axis(placed[loop[0]], frame(normal), frame(ref))})")
        faces.append(w.add(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))
    shell = w.add(f"CLOSED_SHELL('',{_refs(faces)})")
    return w.add(f"MANIFOLD_SOLID_BREP('',#{shell})")


def ball(x, y, diameter, z0, z1, colour=METAL, sides=8):
    """A faceted cylinder standing in for a solder ball, in footprint coordinates."""
    r = diameter / 2 / math.cos(math.pi / sides)  # circumscribed so the flats match the diameter
    polygon = [(x + r * math.cos(math.pi * (2 * k + 1) / sides), y + r * math.sin(math.pi * (2 * k + 1) / sides))
               for k in range(sides)]
    return ("prism", polygon, z0, z1, colour)


def _lead_frame(outward):
    """Rotation from a lead's local frame (u outward, v up, w along the row) to STEP coordinates.

    outward is the footprint-coordinate unit vector (Y down). The along axis is outward x up, which
    keeps the determinant at +1.
    """
    ox, oy = outward[0], -outward[1]
    ax, ay = oy, -ox

    def frame(v):
        u, up, along = v
        return (u * ox + along * ax, u * oy + along * ay, up)

    return frame, (ax, ay)


def write_step(name, boxes, shift=(0.0, 0.0)):
    """Items in footprint coordinates (Y down), moved by shift (footprint mm) before writing:
    - ((x0, y0, z0), (x1, y1, z1), (r, g, b)): a box;
    - ("prism", polygon, z0, z1, colour): a vertical prism, e.g. a ball() or round lead;
    - ("profile", profile, outward, centre, width, colour): a lead bent in its own plane. profile
      is [(u, z)] counter-clockwise, u measured outward from the footprint origin along outward
      ((1, 0) right ...); centre is the footprint point on the lead's centre line at u = 0.
    """
    dx, dy = shift
    w = _Writer()
    app = w.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    w.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
    pctx = w.add(f"PRODUCT_CONTEXT('',#{app},'mechanical')")
    product = w.add(f"PRODUCT('{name}','{name}','',(#{pctx}))")
    w.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{product}))")
    pdf = w.add(f"PRODUCT_DEFINITION_FORMATION('','',#{product})")
    pdctx = w.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")
    pd = w.add(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdctx})")
    pds = w.add(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
    mm = w.add("(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))")
    rad = w.add("(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))")
    sr = w.add("(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT())")
    unc = w.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{mm},'distance_accuracy_value','confusion accuracy')")
    ctx = w.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc})) "
                f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{sr})) REPRESENTATION_CONTEXT('Context #1','3D Context with UNIT and UNCERTAINTY'))")
    origin = w.axis((0, 0, 0), (0, 0, 1), (1, 0, 0))
    solids, styled = [], []
    for item in boxes:
        frame, offset = _identity, (0.0, 0.0, 0.0)
        if item[0] == "profile":
            _, profile, outward, centre, width, colour = item
            frame, (ax, ay) = _lead_frame(outward)
            # Position of the lead centre along the row axis, in STEP coordinates; the shift is added after.
            wc = centre[0] * ax - centre[1] * ay
            polygon, z0, z1 = profile, wc - width / 2, wc + width / 2
            offset = (dx, -dy, 0.0)
        elif item[0] == "prism":
            _, polygon, z0, z1, colour = item
            # Footprint Y is down: mirroring in Y reverses the winding, so reverse the list.
            polygon = [(x + dx, -(y + dy)) for x, y in reversed(polygon)]
        else:
            lo, hi, colour = item
            x0, x1 = sorted((lo[0] + dx, hi[0] + dx))
            y0, y1 = sorted((-(lo[1] + dy), -(hi[1] + dy)))
            z0, z1 = sorted((lo[2], hi[2]))
            if min(x1 - x0, y1 - y0) < 1e-4:
                continue
            polygon = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if z1 - z0 < 1e-4:
            continue
        solid = _prism(w, polygon, z0, z1, frame, offset)
        solids.append(solid)
        rgb = w.shared(f"COLOUR_RGB('',{_f(colour[0])},{_f(colour[1])},{_f(colour[2])})")
        fill_colour = w.shared(f"FILL_AREA_STYLE_COLOUR('',#{rgb})")
        fill = w.shared(f"FILL_AREA_STYLE('',(#{fill_colour}))")
        fill_area = w.shared(f"SURFACE_STYLE_FILL_AREA(#{fill})")
        side = w.shared(f"SURFACE_SIDE_STYLE('',(#{fill_area}))")
        usage = w.shared(f"SURFACE_STYLE_USAGE(.BOTH.,#{side})")
        assignment = w.shared(f"PRESENTATION_STYLE_ASSIGNMENT((#{usage}))")
        styled.append(w.add(f"STYLED_ITEM('color',(#{assignment}),#{solid})"))
    rep = w.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{name}',{_refs([origin, *solids])},#{ctx})")
    w.add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
    w.add(f"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',{_refs(styled)},#{ctx})")
    stamp = _stamp()
    head = ["ISO-10303-21;", "HEADER;", "FILE_DESCRIPTION(('Simplified package model'),'2;1');",
            f"FILE_NAME('{name}.step','{stamp}',(''),(''),'kicad_checker','kicad_checker','');",
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
    body = [f"#{i}={line};" for i, line in enumerate(w.lines, start=1)]
    return "\n".join(head + body + ["ENDSEC;", "END-ISO-10303-21;"]) + "\n"


def _stamp():
    """Fixed timestamp so a regenerated model is byte-identical; SOURCE_DATE_EPOCH overrides it."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
    seconds = int(epoch) if epoch.isdigit() else 946684800  # 2000-01-01
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds))


def package_boxes(land):
    """Boxes for an ipc7351.Land; dimensions are nominal, height is the maximum."""
    m = land.model
    bx, by = m["body"]
    h = m["height"]
    family = m["family"]
    boxes = []
    if family in ("chip", "molded"):
        t, tw = m["terminal"], m["terminal_width"]
        if family == "chip":
            colour = CERAMIC if m["reference"] == "C" else BODY
            boxes.append(((-bx / 2 + t, -by / 2, 0), (bx / 2 - t, by / 2, h), colour))
            for s in (-1, 1):
                boxes.append(((s * bx / 2, -by / 2, 0), (s * (bx / 2 - t), by / 2, h), METAL))
            band_x = -bx / 2 + t
        else:
            standoff = min(m["standoff"], h / 3)
            boxes.append(((-bx / 2, -by / 2, standoff), (bx / 2, by / 2, h), BODY))
            for s in (-1, 1):
                boxes.append(((s * bx / 2, -tw / 2, 0), (s * (bx / 2 - t), tw / 2, standoff), METAL))
            band_x = -bx / 2 + 0.1 * bx
        if land.polarized:
            boxes.append(((band_x, -by / 2, h), (band_x + max(0.1, 0.15 * bx), by / 2, h + 0.01), MARK))
        return boxes
    if family == "tht":
        return _tht_boxes(land)
    if family == "bga":
        standoff = min(m["standoff"], h / 2)
        boxes.append(((-bx / 2, -by / 2, standoff), (bx / 2, by / 2, h), BODY))
        boxes.extend(ball(x, y, m["ball"], 0, standoff) for x, y in land.leads)
        dot = max(0.3, min(bx, by) * 0.06)
        x0, y0 = -bx / 2 + dot, -by / 2 + dot
        boxes.append(((x0, y0, h), (x0 + 2 * dot, y0 + 2 * dot, h + 0.01), MARK))
        return boxes
    standoff, w = m["standoff"], m["terminal_width"]
    cx = m.get("body_cx", 0.0)
    tab = m.get("tab")
    if tab and tab["style"] == "flat_lug":
        # The lug lies on the board under the body and sticks out by the projection on the right.
        lug = max(m["lead_thickness"], 0.3)
        tip = m["span"][0] / 2
        boxes.append(((tip - tab["length"], -tab["width"] / 2, 0), (tip, tab["width"] / 2, lug), METAL))
        standoff = max(standoff, lug)
    boxes.append(((cx - bx / 2, -by / 2, standoff), (cx + bx / 2, by / 2, h), BODY))
    for side, along in land.leads:
        if family == "gullwing":
            boxes.extend(_gullwing_lead(side, along, w, m, standoff))
        else:
            boxes.append(_rotate(side, along, w, (bx if side in ("left", "right") else by) / 2, m["terminal"], 0, standoff))
    if tab and tab["style"] == "gullwing":
        boxes.extend(_gullwing_lead("right", 0.0, tab["width"], m, standoff))
    if m["ep"]:
        ex, ey = m["ep"]
        boxes.append(((-ex / 2, -ey / 2, 0), (ex / 2, ey / 2, standoff), METAL))
    dot = max(0.15, min(bx, by) * 0.08)
    x0, y0 = cx - bx / 2 + dot, -by / 2 + dot
    boxes.append(((x0, y0, h), (x0 + 2 * dot, y0 + 2 * dot, h + 0.01), MARK))
    return boxes


OUTWARD = {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}


def gullwing_profile(body_edge, tip, terminal, thickness, z_arm):
    """Lead outline in its bending plane, counter-clockwise: arm from the body, leg down, foot out.

    body_edge and tip are distances from the footprint origin along the lead's outward axis.
    """
    t = thickness
    knee = max(body_edge, tip - terminal)
    leg_out = min(knee + t, tip)
    z_top = z_arm + t / 2
    points = [(knee, 0.0), (tip, 0.0)]
    if tip - leg_out > 1e-3:
        points += [(tip, t), (leg_out, t)]
    points += [(leg_out, z_top)]
    if knee - body_edge > 1e-3:
        points += [(body_edge, z_top), (body_edge, z_arm - t / 2), (knee, z_arm - t / 2)]
    else:
        points += [(knee, z_top)]
    return points


def _gullwing_lead(side, along, w, m, standoff):
    t = m["lead_thickness"]
    cx = m.get("body_cx", 0.0)
    half_body = (m["body"][0] if side in ("left", "right") else m["body"][1]) / 2
    half_body += {"left": -cx, "right": cx}.get(side, 0.0)  # distance from the origin to this body edge
    tip = (m["span"][0] if side in ("left", "right") else m["span"][1]) / 2
    z_arm = max(t * 1.5, standoff + (m["height"] - standoff) * 0.35)
    centre = (0.0, along) if side in ("left", "right") else (along, 0.0)
    return [("profile", gullwing_profile(half_body, tip, m["terminal"], t, z_arm), OUTWARD[side], centre, w, METAL)]


def _rotate(side, along, width, outer, depth, z0, z1):
    """A lead segment reaching from `outer - depth` to `outer`, measured outward from the centre."""
    if side in ("left", "right"):
        s = -1 if side == "left" else 1
        return ((s * outer, along - width / 2, z0), (s * (outer - depth), along + width / 2, z1), METAL)
    s = 1 if side == "bottom" else -1
    return ((along - width / 2, s * outer, z0), (along + width / 2, s * (outer - depth), z1), METAL)


def body_box(bx, by, h):
    return [((-bx / 2, -by / 2, 0), (bx / 2, by / 2, h), BODY)]


def _tht_boxes(land):
    m = land.model
    (bx, by), h, standoff = m["body"], m["height"], m["standoff"]
    cx, cy = m["body_center"]
    kind, lw, lt = m["lead"]
    x0, x1, y0, y1 = cx - bx / 2, cx + bx / 2, cy - by / 2, cy + by / 2
    boxes = [((x0, y0, standoff), (x1, y1, h), BODY)]
    mid = standoff + (h - standoff) / 2
    for x, y in land.leads:
        inside = x0 < x < x1 and y0 < y < y1
        top = standoff if inside else mid + lt / 2
        if kind == "round":
            boxes.append(ball(x, y, lw, -m["below"], top))
        else:
            boxes.append(((x - lw / 2, y - lt / 2, -m["below"]), (x + lw / 2, y + lt / 2, top), METAL))
        if not inside:
            # Bend from the post into the nearest body face (axial and similar parts).
            nx, ny = min(max(x, x0), x1), min(max(y, y0), y1)
            if abs(nx - x) > lw / 2:
                a, b = sorted((x + (lw / 2 if nx > x else -lw / 2), nx))
                boxes.append(((a, y - lw / 2, mid - lt / 2), (b, y + lw / 2, mid + lt / 2), METAL))
            elif abs(ny - y) > lw / 2:
                a, b = sorted((y + (lw / 2 if ny > y else -lw / 2), ny))
                boxes.append(((x - lw / 2, a, mid - lt / 2), (x + lw / 2, b, mid + lt / 2), METAL))
    px, py = land.leads[0]
    dot = max(0.3, min(bx, by) * 0.06)
    mx = x0 + dot if px <= cx else x1 - 3 * dot
    my = y0 + dot if py <= cy else y1 - 3 * dot
    boxes.append(((mx, my, h), (mx + 2 * dot, my + 2 * dot, h + 0.01), MARK))
    return boxes
