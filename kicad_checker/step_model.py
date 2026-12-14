"""Simplified STEP (AP214) package models built from coloured boxes and faceted balls.

The model uses KiCad's 3D convention: millimetres, X right, Y up (board-top view), Z up from
the board surface, origin at the footprint origin. Footprint Y points down, so it is negated.
"""
import datetime
import math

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


def _prism(w, polygon, z0, z1):
    """Solid extruded from a convex polygon given counter-clockwise in the XY plane (STEP coordinates)."""
    n = len(polygon)
    corners = [(x, y, z0) for x, y in polygon] + [(x, y, z1) for x, y in polygon]
    vertices = [w.add(f"VERTEX_POINT('',#{w.point(*c)})") for c in corners]
    edges = {}

    def edge(a, b):
        if (b, a) in edges:
            return edges[(b, a)], ".F."
        if (a, b) not in edges:
            pa, pb = corners[a], corners[b]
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
        plane = w.add(f"PLANE('',#{w.axis(corners[loop[0]], normal, ref)})")
        faces.append(w.add(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))
    shell = w.add(f"CLOSED_SHELL('',{_refs(faces)})")
    return w.add(f"MANIFOLD_SOLID_BREP('',#{shell})")


def ball(x, y, diameter, z0, z1, colour=METAL, sides=8):
    """A faceted cylinder standing in for a solder ball, in footprint coordinates."""
    r = diameter / 2 / math.cos(math.pi / sides)  # circumscribed so the flats match the diameter
    polygon = [(x + r * math.cos(math.pi * (2 * k + 1) / sides), y + r * math.sin(math.pi * (2 * k + 1) / sides))
               for k in range(sides)]
    return ("prism", polygon, z0, z1, colour)


def write_step(name, boxes):
    """boxes: ((x0, y0, z0), (x1, y1, z1), (r, g, b)) or ball(...) prisms, in footprint coordinates (Y down)."""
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
        if item[0] == "prism":
            _, polygon, z0, z1, colour = item
            # Footprint Y is down: mirroring in Y reverses the winding, so reverse the list.
            polygon = [(x, -y) for x, y in reversed(polygon)]
        else:
            lo, hi, colour = item
            x0, x1 = sorted((lo[0], hi[0]))
            y0, y1 = sorted((-lo[1], -hi[1]))
            z0, z1 = sorted((lo[2], hi[2]))
            if min(x1 - x0, y1 - y0) < 1e-4:
                continue
            polygon = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if z1 - z0 < 1e-4:
            continue
        solid = _prism(w, polygon, z0, z1)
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
    stamp = datetime.date.today().isoformat() + "T00:00:00"
    head = ["ISO-10303-21;", "HEADER;", "FILE_DESCRIPTION(('Simplified package model'),'2;1');",
            f"FILE_NAME('{name}.step','{stamp}',(''),(''),'kicad_checker','kicad_checker','');",
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
    body = [f"#{i}={line};" for i, line in enumerate(w.lines, start=1)]
    return "\n".join(head + body + ["ENDSEC;", "END-ISO-10303-21;"]) + "\n"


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
    if family == "bga":
        standoff = min(m["standoff"], h / 2)
        boxes.append(((-bx / 2, -by / 2, standoff), (bx / 2, by / 2, h), BODY))
        boxes.extend(ball(x, y, m["ball"], 0, standoff) for x, y in land.leads)
        dot = max(0.3, min(bx, by) * 0.06)
        x0, y0 = -bx / 2 + dot, -by / 2 + dot
        boxes.append(((x0, y0, h), (x0 + 2 * dot, y0 + 2 * dot, h + 0.01), MARK))
        return boxes
    standoff, w = m["standoff"], m["terminal_width"]
    boxes.append(((-bx / 2, -by / 2, standoff), (bx / 2, by / 2, h), BODY))
    for side, along in land.leads:
        if family == "gullwing":
            boxes.extend(_gullwing_lead(side, along, w, m, standoff))
        else:
            boxes.append(_rotate(side, along, w, (bx if side in ("left", "right") else by) / 2, m["terminal"], 0, standoff))
    if m["ep"]:
        ex, ey = m["ep"]
        boxes.append(((-ex / 2, -ey / 2, 0), (ex / 2, ey / 2, standoff), METAL))
    dot = max(0.15, min(bx, by) * 0.08)
    x0, y0 = -bx / 2 + dot, -by / 2 + dot
    boxes.append(((x0, y0, h), (x0 + 2 * dot, y0 + 2 * dot, h + 0.01), MARK))
    return boxes


def _gullwing_lead(side, along, w, m, standoff):
    t = m["lead_thickness"]
    half_body = (m["body"][0] if side in ("left", "right") else m["body"][1]) / 2
    tip = (m["span"][0] if side in ("left", "right") else m["span"][1]) / 2
    knee = max(half_body, tip - m["terminal"])
    z_arm = max(t, standoff + (m["height"] - standoff) * 0.35)
    parts = []
    if knee - half_body > 1e-3:
        parts.append(_rotate(side, along, w, knee, knee - half_body, z_arm - t / 2, z_arm + t / 2))
    leg_out = min(knee + t, tip)
    parts.append(_rotate(side, along, w, leg_out, leg_out - knee, t, z_arm + t / 2))
    if tip - leg_out > 1e-3:
        parts.append(_rotate(side, along, w, tip, tip - leg_out, 0, t))
    parts.append(_rotate(side, along, w, leg_out, leg_out - knee, 0, t))
    return parts


def _rotate(side, along, width, outer, depth, z0, z1):
    """A lead segment reaching from `outer - depth` to `outer`, measured outward from the centre."""
    if side in ("left", "right"):
        s = -1 if side == "left" else 1
        return ((s * outer, along - width / 2, z0), (s * (outer - depth), along + width / 2, z1), METAL)
    s = 1 if side == "bottom" else -1
    return ((along - width / 2, s * outer, z0), (along + width / 2, s * (outer - depth), z1), METAL)


def body_box(bx, by, h):
    return [((-bx / 2, -by / 2, 0), (bx / 2, by / 2, h), BODY)]
