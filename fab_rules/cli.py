"""Command line: python3 -m fab_rules {generate,install,preflight,presets,fabs}."""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import sys
from pathlib import Path

from . import layers as _layers
from . import preflight as _preflight
from .board import read_board
from .generator import render_file, split_existing
from .profile import ACCEPT_KEYS, FINISHES, MASK_COLORS, TIERS, Profile, profile_from_board

PRESETS = [
    dict(layers=2, outer_oz=1, thickness=1.6, finish="HASL_LF"),
    dict(layers=2, outer_oz=1, thickness=1.6, finish="ENIG"),
    dict(layers=2, outer_oz=2, thickness=1.6, finish="HASL_LF"),
    dict(layers=4, outer_oz=1, inner_oz=0.5, thickness=1.6, finish="ENIG"),
    dict(layers=4, outer_oz=1, inner_oz=0.5, thickness=0.8, finish="ENIG"),
    dict(layers=6, outer_oz=1, inner_oz=0.5, thickness=1.6, finish="ENIG"),
    dict(layers=8, outer_oz=1, inner_oz=0.5, thickness=1.6, finish="ENIG"),
]


def _add_profile_args(ap: argparse.ArgumentParser) -> None:
    g = ap.add_argument_group("profile (overrides what is read from the board)")
    g.add_argument("--layers", type=int)
    g.add_argument("--outer-oz", type=float)
    g.add_argument("--inner-oz", type=float)
    g.add_argument("--thickness", type=float, help="board thickness, mm")
    g.add_argument("--finish", choices=FINISHES)
    g.add_argument("--mask", dest="mask_color", choices=MASK_COLORS)
    g.add_argument("--tier", choices=TIERS, default=None,
                   help="tiered (default): error beyond the fab's limits, warning for paid options")
    g.add_argument("--accept", default="",
                   help=f"comma list of paid options you accept (no warnings): {','.join(ACCEPT_KEYS)}")
    lay = ap.add_argument_group("rule layers")
    lay.add_argument("--fab", default=None,
                     help=f"fab profile: {', '.join(_layers.available_fabs())} or a .json file (default {_layers.DEFAULT_FAB})")
    lay.add_argument("--class", dest="design_class", default=None,
                     help="design class: 2, 3 (IPC Class 2/3 files) or a .json file (default: none)")
    lay.add_argument("--house", default=None,
                     help="house rules: default, none or a .json file (default: default)")


def _profile(args, board_path: Path | None) -> Profile:
    over = dict(layers=args.layers, outer_oz=args.outer_oz, inner_oz=args.inner_oz,
                thickness=args.thickness, finish=args.finish, mask_color=args.mask_color,
                tier=args.tier, fab=getattr(args, "fab", None), design_class=getattr(args, "design_class", None),
                house=getattr(args, "house", None))
    if over["house"] is not None and str(over["house"]).lower() == "none":
        over["house"] = "none"
    accept = [a.strip() for a in args.accept.split(",") if a.strip()]
    if board_path:
        p = profile_from_board(read_board(board_path), **over)
    else:
        p = Profile(**{k: v for k, v in over.items() if v is not None})
        p.notes = ["profile from command line"]
    p.accept = accept
    problems = p.validate()
    try:
        p.rules()  # fails early on an unknown fab, class or house file
    except ValueError as exc:
        problems.append(str(exc))
    if problems:
        raise SystemExit("error: " + "; ".join(problems))
    return p


def _resolve_board(path: Path) -> Path:
    if path.is_dir():
        boards = sorted(path.glob("*.kicad_pcb"))
        if len(boards) != 1:
            raise SystemExit(f"error: expected one .kicad_pcb in {path}, found {len(boards)}")
        return boards[0]
    if path.suffix == ".kicad_pro":
        return path.with_suffix(".kicad_pcb")
    return path


def cmd_generate(args) -> int:
    board = _resolve_board(Path(args.board)) if args.board else None
    p = _profile(args, board)
    text = render_file(p)
    if args.output:
        out = Path(args.output)
        if out.exists() and not args.force:
            raise SystemExit(f"error: {out} exists (use --force, or 'install' to keep your own rules)")
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out}")
    else:
        sys.stdout.write(text)
    for n in p.notes:
        print(f"  {n}", file=sys.stderr)
    return 0


def cmd_install(args) -> int:
    board = _resolve_board(Path(args.project))
    if not board.exists():
        raise SystemExit(f"error: {board} not found")
    p = _profile(args, board)
    target = board.with_suffix(".kicad_dru")
    user = ""
    if target.exists():
        existing = target.read_text(encoding="utf-8")
        generated, user = split_existing(existing)
        if not generated and not (args.merge or args.force):
            raise SystemExit(
                f"error: {target.name} already has rules that were not made by this tool.\n"
                "  --merge  keep them after the generated block (they then override it)\n"
                "  --force  replace the file (a backup is kept)")
        if args.force and not generated:
            user = ""
    text = render_file(p, user_rules=user)
    print("Profile: " + "; ".join(p.notes))
    if args.dry_run:
        print(f"dry run: would write {target} ({len(text.splitlines())} lines"
              + (", keeping your rules below the generated block" if user.strip() else "") + ")")
        return 0
    if target.exists():
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = target.with_name(f"{target.name}.bak-{stamp}")
        n = 1
        while backup.exists():
            n += 1
            backup = target.with_name(f"{target.name}.bak-{stamp}-{n}")
        shutil.copy2(target, backup)
        print(f"backup: {backup.name}")
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}")
    print("In KiCad: reopen Board Setup (or the board) so the new rules load, then run DRC.")
    return 0


def cmd_preflight(args) -> int:
    board = _resolve_board(Path(args.board))
    info = read_board(board)
    p = _profile(args, board)
    caps = p.rules()
    findings = _preflight.run(info, p, caps, rules_path=board.with_suffix(".kicad_dru"))
    if args.json:
        print(json.dumps({"board": str(board), "profile": json.loads(p.to_json()),
                          "detected": p.notes, "layers": _preflight.layers_json(caps),
                          "findings": _preflight.to_dicts(findings)}, indent=2))
    else:
        print(_preflight.format_text(findings, p, caps))
    return 1 if any(f.severity == "error" for f in findings) else 0


def cmd_presets(args) -> int:
    fab = args.fab or _layers.DEFAULT_FAB
    fab_id = _layers.load_layer("fab", fab)["fab"]["id"]
    out = Path(args.output) if args.output else Path(__file__).with_name("presets") / fab_id
    out.mkdir(parents=True, exist_ok=True)
    for spec in PRESETS:
        p = Profile(**spec, fab=fab)
        try:
            text = render_file(p)
        except ValueError as exc:
            print(f"skipped {p.key()}: {exc}")
            continue
        path = out / f"{p.key()}.kicad_dru"
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    return 0


def cmd_fabs(args) -> int:
    for fab_id in _layers.available_fabs():
        caps = _layers.load_rules(fab_id, None, None)
        m = _layers.meta(caps)
        f = m["fab"]
        print(f"{fab_id:<12} {f['name']} ({f.get('source', 'no source')}, snapshot {f.get('snapshot', '?')}); "
              f"{len(m['not_checked'])} optional requirements not published")
    return 0


def _utf8_console() -> None:
    """Reports use characters such as ≥, µ and →. A console or pipe with a legacy code page
    (Windows cp1252) must not turn them into a crash."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # a replaced stream (tests, the run log tee): leave it alone


def main(argv=None) -> int:
    _utf8_console()
    ap = argparse.ArgumentParser(prog="python3 -m fab_rules",
                                 description="Fabrication rules for KiCad 10 from a fab profile, "
                                             "an optional design class and house rules")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="print or write a .kicad_dru for a profile or board")
    g.add_argument("--board", help=".kicad_pcb / .kicad_pro / project folder to read the stackup from")
    g.add_argument("-o", "--output", help="output file (default: stdout)")
    g.add_argument("--force", action="store_true")
    _add_profile_args(g)
    g.set_defaults(func=cmd_generate)

    i = sub.add_parser("install", help="write <project>.kicad_dru next to the board")
    i.add_argument("project", help=".kicad_pro / .kicad_pcb / project folder")
    i.add_argument("--merge", action="store_true", help="keep existing hand-written rules after the generated block")
    i.add_argument("--force", action="store_true", help="replace existing hand-written rules (backup kept)")
    i.add_argument("--dry-run", action="store_true")
    _add_profile_args(i)
    i.set_defaults(func=cmd_install)

    f = sub.add_parser("preflight", help="board-level fab checks DRC cannot do")
    f.add_argument("board", help=".kicad_pcb / .kicad_pro / project folder")
    f.add_argument("--json", action="store_true")
    _add_profile_args(f)
    f.set_defaults(func=cmd_preflight)

    pr = sub.add_parser("presets", help="regenerate the ready-made preset files for a fab")
    pr.add_argument("--fab", default=None, help="fab profile (default jlcpcb)")
    pr.add_argument("-o", "--output", default=None, help="folder (default: presets/<fab id>)")
    pr.set_defaults(func=cmd_presets)

    fb = sub.add_parser("fabs", help="list the fab profiles")
    fb.set_defaults(func=cmd_fabs)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}")
