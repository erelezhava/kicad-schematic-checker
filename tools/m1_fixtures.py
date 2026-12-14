"""M1 fixture boards: one small KiCad 10 board per requirement group, with a violation just
below the limit and a control at the limit. The limit is read from the active rule layers, so
the same fixtures test any fab profile.

Needs KiCad's Python module (pcbnew), e.g. /usr/bin/python3 on Linux with KiCad 10 installed:

    /usr/bin/python3 tools/m1_fixtures.py OUT [--fab jlcpcb] [--class 3] [--house default]

Each fixture is OUT/<name>/<name>.kicad_pro + .kicad_pcb + expect.json (rule names that must and
must not appear). Then run the normal review path and compare:

    python3 -m kicad_checker run OUT/<name>/<name>.kicad_pro --checks fab --offline -y
    python3 tools/m1_fixtures.py --compare OUT
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fab_rules import layers as fab_layers  # noqa: E402
from fab_rules.generator import _Builder  # noqa: E402
from fab_rules.profile import Profile  # noqa: E402

STEP = 0.01  # how far below the limit the violating item sits, mm

# Reference build of M1 (docs/m1-coverage.md).
REFERENCE = dict(layers=4, outer_oz=1.0, inner_oz=0.5, thickness=1.6, finish="ENIG", mask_color="green")

STACKUP_4L = """(stackup
			(layer "F.SilkS" (type "Top Silk Screen"))
			(layer "F.Paste" (type "Top Solder Paste"))
			(layer "F.Mask" (type "Top Solder Mask") (color "{mask}") (thickness 0.01))
			(layer "F.Cu" (type "copper") (thickness {outer}))
			(layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "In1.Cu" (type "copper") (thickness {inner}))
			(layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "In2.Cu" (type "copper") (thickness {inner}))
			(layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness {outer}))
			(layer "B.Mask" (type "Bottom Solder Mask") (color "{mask}") (thickness 0.01))
			(layer "B.Paste" (type "Bottom Solder Paste"))
			(layer "B.SilkS" (type "Bottom Silk Screen"))
			(copper_finish "{finish}")
			(dielectric_constraints no)
		)
		"""
OZ_MM = 0.035


def mm(value: float) -> int:
    import pcbnew
    return pcbnew.FromMM(value)


class Fixture:
    """A 4-layer board with an outline; items are added in mm."""

    def __init__(self, name: str, size=(40.0, 30.0)):
        import pcbnew
        self.pcbnew = pcbnew
        self.name = name
        self.board = pcbnew.BOARD()
        self.board.SetCopperLayerCount(REFERENCE["layers"])
        self.board.GetDesignSettings().SetBoardThickness(mm(REFERENCE["thickness"]))
        self.nets: dict[str, object] = {}
        w, h = size
        for (x0, y0), (x1, y1) in (((0, 0), (w, 0)), ((w, 0), (w, h)), ((w, h), (0, h)), ((0, h), (0, 0))):
            seg = pcbnew.PCB_SHAPE(self.board)
            seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
            seg.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
            seg.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
            seg.SetLayer(pcbnew.Edge_Cuts)
            seg.SetWidth(mm(0.05))
            self.board.Add(seg)
        self.expect = {"must": [], "must_not": []}

    def net(self, name: str):
        if name not in self.nets:
            item = self.pcbnew.NETINFO_ITEM(self.board, name)
            self.board.Add(item)
            self.nets[name] = item
        return self.nets[name]

    def track(self, start, end, width, layer, net):
        t = self.pcbnew.PCB_TRACK(self.board)
        t.SetStart(self.pcbnew.VECTOR2I(mm(start[0]), mm(start[1])))
        t.SetEnd(self.pcbnew.VECTOR2I(mm(end[0]), mm(end[1])))
        t.SetWidth(mm(width))
        t.SetLayer(layer)
        t.SetNet(self.net(net))
        self.board.Add(t)

    def via(self, at, hole, diameter, net):
        v = self.pcbnew.PCB_VIA(self.board)
        v.SetPosition(self.pcbnew.VECTOR2I(mm(at[0]), mm(at[1])))
        v.SetDrill(mm(hole))
        v.SetWidth(mm(diameter))
        v.SetViaType(self.pcbnew.VIATYPE_THROUGH)
        v.SetLayerPair(self.pcbnew.F_Cu, self.pcbnew.B_Cu)
        v.SetNet(self.net(net))
        self.board.Add(v)

    def save(self, out: Path) -> Path:
        folder = out / self.name
        folder.mkdir(parents=True, exist_ok=True)
        pcb = folder / f"{self.name}.kicad_pcb"
        self.pcbnew.SaveBoard(str(pcb), self.board)
        text = pcb.read_text(encoding="utf-8")
        stack = STACKUP_4L.format(mask=REFERENCE["mask_color"].capitalize(), outer=REFERENCE["outer_oz"] * OZ_MM,
                                  inner=REFERENCE["inner_oz"] * OZ_MM, finish=REFERENCE["finish"])
        text = re.sub(r"\(setup\s*\n", lambda m: m.group(0) + "\t\t" + stack, text, count=1)
        pcb.write_text(text, encoding="utf-8")
        pro = pcb.with_suffix(".kicad_pro")
        # Netclass clearance and board minimums at zero, so only the generated fab rules decide;
        # dangling test tracks are not findings.
        pro.write_text(json.dumps({
            "meta": {"filename": pro.name, "version": 3},
            "board": {"design_settings": {
                "rules": {"min_clearance": 0.0, "min_track_width": 0.0, "min_via_diameter": 0.0,
                          "min_through_hole_diameter": 0.0, "min_hole_to_hole": 0.0, "min_hole_clearance": 0.0,
                          "min_copper_edge_clearance": 0.0, "min_via_annular_width": 0.0},
                "rule_severities": {"track_dangling": "ignore", "via_dangling": "ignore",
                                    "unconnected_items": "ignore"}}},
            "net_settings": {"classes": [{"name": "Default", "clearance": 0.0, "track_width": 0.1,
                                          "via_diameter": 0.6, "via_drill": 0.3, "priority": 2147483647}]},
        }, indent=2) + "\n")
        (folder / "expect.json").write_text(json.dumps(self.expect, indent=2) + "\n")
        return pcb


def outer_copper(b: _Builder, out: Path) -> Path:
    """trace_space.multilayer_outer: two different-net track pairs on F.Cu, one just below the
    limit and one at it. Only the first pair may be reported."""
    limit = b.outer_trace()
    f = Fixture("m1_outer_copper")
    w = max(0.2, limit)
    for y, gap, tag in ((10.0, round(limit - STEP, 4), "below"), (20.0, limit, "at")):
        f.track((5, y), (35, y), w, f.pcbnew.F_Cu, f"A_{tag}")
        f.track((5, y + w + gap), (35, y + w + gap), w, f.pcbnew.F_Cu, f"B_{tag}")
    name = b.label(f"{b.F} clearance: outer copper min")
    f.expect = {"requirement": "trace_space.multilayer_outer[1]", "limit_mm": limit,
                "must": [{"rule": name, "nets": ["A_below", "B_below"]}],
                "must_not": [{"rule": name, "nets": ["A_at", "B_at"]}]}
    return f.save(out)


def _pairs(f: Fixture, layer, limit: float, width: float, y0: float, tag: str = ""):
    """Two parallel different-net track pairs: gap just below the limit, and at it."""
    for y, gap, kind in ((y0, round(limit - STEP, 4), "below"), (y0 + 8, limit, "at")):
        f.track((5, y), (35, y), width, layer, f"A{tag}_{kind}")
        f.track((5, y + width + gap), (35, y + width + gap), width, layer, f"B{tag}_{kind}")


def _expect(requirement, limit, rule, below, at):
    return {"requirement": requirement, "limit_mm": limit,
            "must": [{"rule": rule, "nets": below}], "must_not": [{"rule": rule, "nets": at}]}


def _merge(*parts):
    out = {"requirement": [], "limit_mm": [], "must": [], "must_not": []}
    for p in parts:
        out["requirement"].append(p["requirement"])
        out["limit_mm"].append(p["limit_mm"])
        out["must"] += p["must"]
        out["must_not"] += p["must_not"]
    return out


def inner_copper(b: _Builder, out: Path) -> Path:
    """trace_space.multilayer_inner: the same two pairs on In1.Cu."""
    limit = b.inner_trace()
    f = Fixture("m1_inner_copper")
    _pairs(f, f.pcbnew.In1_Cu, limit, max(0.2, limit), 10.0)
    f.expect = _expect("trace_space.multilayer_inner[0.5]", limit, f"{b.label(b.F + ' clearance: inner copper min')}",
                       ["A_below", "B_below"], ["A_at", "B_at"])
    return f.save(out)


def track_width(b: _Builder, out: Path) -> Path:
    """trace_space.*: one track just under the minimum width and one at it, outer and inner."""
    f = Fixture("m1_track_width")
    parts = []
    for layer, limit, side, y in ((f.pcbnew.F_Cu, b.outer_trace(), "outer", 8.0), (f.pcbnew.In1_Cu, b.inner_trace(), "inner", 18.0)):
        f.track((5, y), (35, y), round(limit - STEP, 4), layer, f"W_{side}_below")
        f.track((5, y + 4), (35, y + 4), limit, layer, f"W_{side}_at")
        rule = b.label(f"{b.F} track: {side} min width")
        parts.append(_expect(f"trace_space.multilayer_{side}", limit, rule, [f"W_{side}_below"], [f"W_{side}_at"]))
    f.expect = _merge(*parts)
    return f.save(out)


def via_size(b: _Builder, out: Path) -> Path:
    """via.hole_min, via.diameter_min, via.diameter_over_hole_min (annular ring).
    With JLC numbers the diameter minimum equals hole minimum + 2 x ring, so a via below the
    diameter minimum is also below one of the other two; the fixture records that."""
    hole, dia = b.via_hole_abs(), b.via_dia_abs()
    ring2 = b.get("via.diameter_over_hole_min")
    f = Fixture("m1_via_size")
    items = [("V_hole_below", round(hole - STEP, 4), 0.4), ("V_hole_at", hole, 0.4),
             ("V_dia_below", round(dia - STEP - ring2, 4), round(dia - STEP, 4)), ("V_dia_at", round(dia - ring2, 4), dia),
             ("V_ring_below", 0.3, round(0.3 + ring2 - 2 * STEP, 4)), ("V_ring_at", 0.3, round(0.3 + ring2, 4))]
    for k, (net, h, d) in enumerate(items):
        f.via((6 + 5 * k, 15), h, d, net)
    f.expect = _merge(
        _expect("via.hole_min", hole, b.label(f"{b.F} via: hole min"), ["V_hole_below"], ["V_hole_at"]),
        _expect("via.diameter_min", dia, b.label(f"{b.F} via: diameter min"), ["V_dia_below"], ["V_dia_at"]),
        _expect("via.diameter_over_hole_min", ring2, b.label(f"{b.F} via: annular ring min"), ["V_ring_below"], ["V_ring_at"]))
    return f.save(out)


def hole_spacing(b: _Builder, out: Path) -> Path:
    """drill.via_hole_to_hole (same-net vias, so copper overlap is allowed) and
    clearance.via_hole_to_track (via hole edge to a different-net track)."""
    h2h = b.get("drill.via_hole_to_hole")
    h2t = b.get("clearance.via_hole_to_track")
    f = Fixture("m1_hole_spacing")
    hole, dia = 0.3, 0.5
    for x, gap, kind in ((8, round(h2h - STEP, 4), "below"), (20, h2h, "at")):
        f.via((x, 8), hole, dia, f"H_{kind}")
        f.via((x + hole + gap, 8), hole, dia, f"H_{kind}")
    w = 0.2
    for x, gap, kind in ((8, round(h2t - STEP, 4), "below"), (20, h2t, "at")):
        f.via((x, 20), hole, dia, f"VT_{kind}")
        y = 20 + hole / 2 + gap + w / 2
        f.track((x - 3, y), (x + 3, y), w, f.pcbnew.F_Cu, f"T_{kind}")
    f.expect = _merge(
        _expect("drill.via_hole_to_hole", h2h, b.label(f"{b.F} drill: hole to hole min"), ["H_below"], ["H_at"]),
        _expect("clearance.via_hole_to_track", h2t, b.label(f"{b.F} clearance: via hole to copper"),
                ["VT_below", "T_below"], ["VT_at", "T_at"]))
    return f.save(out)


def edge(b: _Builder, out: Path) -> Path:
    """clearance.copper_to_routed_edge: tracks parallel to the routed edge."""
    limit = b.get("clearance.copper_to_routed_edge")
    f = Fixture("m1_edge")
    w = 0.2
    f.track((5, limit - STEP + w / 2), (15, limit - STEP + w / 2), w, f.pcbnew.F_Cu, "E_below")
    f.track((20, limit + w / 2), (30, limit + w / 2), w, f.pcbnew.F_Cu, "E_at")
    f.expect = _expect("clearance.copper_to_routed_edge", limit, b.label(f"{b.F} edge: copper to routed edge"),
                       ["E_below"], ["E_at"])
    return f.save(out)


FIXTURES = {"outer_copper": outer_copper, "inner_copper": inner_copper, "track_width": track_width,
            "via_size": via_size, "hole_spacing": hole_spacing, "edge": edge}


def build(args) -> int:
    p = Profile(**REFERENCE, fab=args.fab, design_class=args.design_class, house=args.house)
    b = _Builder(p, fab_layers.load_rules(p.fab, p.design_class, p.house))
    out = Path(args.out)
    for name in args.only or FIXTURES:
        print(f"wrote {FIXTURES[name](b, out)}")
    return 0


def compare(out: Path) -> int:
    """Check each fixture's newest report against its expect.json."""
    status = 0
    for expect_path in sorted(out.glob("*/expect.json")):
        folder = expect_path.parent
        expect = json.loads(expect_path.read_text())
        reports = sorted(folder.glob(f"{folder.name}_report_R*/03_fab/drc.json"),
                         key=lambda p: int(re.search(r"_R(\d+)", str(p)).group(1)))
        if not reports:
            print(f"{folder.name}: no report yet")
            status = max(status, 2)
            continue
        drc = json.loads(reports[-1].read_text())
        found = []
        for v in drc.get("violations", []):
            # kicad-cli names the net in brackets in each item's description: "Track [A_below] on F.Cu"
            nets = {m for i in v.get("items", []) for m in re.findall(r"\[([^\]]+)\]", i.get("description", ""))}
            found.append((v.get("description", ""), nets))

        def hit(entry):
            return any(entry["rule"] in desc and set(entry["nets"]) <= nets_found for desc, nets_found in found)

        missing = [e for e in expect["must"] if not hit(e)]
        unwanted = [e for e in expect["must_not"] if hit(e)]
        ok = not missing and not unwanted
        print(f"{folder.name}: {'PASS' if ok else 'FAIL'} ({reports[-1].relative_to(out)})")
        for e in missing:
            print(f"    missing: {e['rule']} on {e['nets']}")
        for e in unwanted:
            print(f"    false alarm: {e['rule']} on {e['nets']}")
        asked = [e["rule"] for e in expect["must"] + expect["must_not"]]
        others = sorted({d for d, _ in found if not any(r in d for r in asked)})
        for d in others:
            print(f"    also reported: {d}")
        if not ok:
            status = 1
    return status


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", help="folder for the fixture projects")
    ap.add_argument("--fab", default=fab_layers.DEFAULT_FAB)
    ap.add_argument("--class", dest="design_class")
    ap.add_argument("--house", default=fab_layers.DEFAULT_HOUSE)
    ap.add_argument("--only", nargs="*", choices=sorted(FIXTURES))
    ap.add_argument("--compare", action="store_true", help="check the newest reports against expect.json")
    args = ap.parse_args(argv)
    return compare(Path(args.out)) if args.compare else build(args)


if __name__ == "__main__":
    sys.exit(main())
