"""Set symbol fields by reference: the owner's own values, written with fill-manufacturer's safety.

    python3 -m kicad_checker set-fields PROJECT IC2.MPN=STM32L412CBU6TR IC2.Manufacturer=STMicroelectronics
    python3 -m kicad_checker set-fields PROJECT --csv parts.csv            # Reference column + one per field
    ... --apply                                                             # write (close KiCad first)

`MPN` and `Manufacturer` (or any of their accepted spellings, see identification) mean the role:
every existing field of that role on the symbol gets the value, which also settles conflicting
fields. A symbol without one gets a hidden field: named the way the project already names it
(PRT.NUM, MPN, ...) for plain MPN / Manufacturer, or as typed (IC2.PRT.NUM=...). Any other name
is that exact field, added hidden when missing.

Safety: preview by default; unknown references stop the run before anything is written; Reference
cannot be set; KiCad must not have the project open; every file is checked to parse, then replaced
atomically; line endings are kept; --backup keeps *.kicad_sch.bak-<time>.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

from .core import IDENTITY_ALIASES
from .fill import check_locks, new_property, read_exact, symbol_refs, write_plans
from .schematic import design_files, key, parse, quote, root_schematic

ROLE_DEFAULT = {"part_number": "MPN", "manufacturer": "Manufacturer"}
FORBIDDEN = {"reference"}


def role_of(field: str):
    k = key(field)
    return next((role for role in ROLE_DEFAULT if k in IDENTITY_ALIASES[role]), None)


def parse_assignment(text: str):
    """'IC2.MPN=STM32L412CBU6TR' -> ('IC2', 'MPN', 'STM32L412CBU6TR')."""
    match = re.fullmatch(r"\s*([^.=\s]+)\.([^=]+?)\s*=(.*)", text, re.DOTALL)
    if not match:
        raise ValueError(f"Not REF.FIELD=VALUE: {text!r}")
    ref, field, value = match.group(1), match.group(2).strip(), match.group(3).strip()
    return ref, field, value


def read_csv(path) -> list[tuple[str, str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return []
    ref_col = next((c for c in rows[0] if c and key(c) in {"reference", "ref", "designator", "refdes"}), None)
    if not ref_col:
        raise ValueError(f"{path}: needs a Reference column")
    out = []
    for row in rows:
        refs = [r.strip() for r in re.split(r"[,\s]+", row.get(ref_col) or "") if r.strip()]
        for ref in refs:  # "R1, R2" or "R1 R2" in one cell
            for col, value in row.items():
                if col and col != ref_col and (value or "").strip():
                    out.append((ref, col.strip(), value.strip()))
    return out


def wanted_from(assignments) -> dict:
    """{ref: {field: value}}; one value per field and ref."""
    wanted: dict[str, dict[str, str]] = {}
    for ref, field, value in assignments:
        if key(field) in FORBIDDEN:
            raise ValueError(f"{ref}: the Reference field is not set here (use KiCad's annotation)")
        if not value:
            raise ValueError(f"{ref}.{field}: empty value (clear fields in KiCad)")
        old = wanted.setdefault(ref, {}).get(field)
        if old is not None and old != value:
            raise ValueError(f"{ref}.{field} given twice: {old!r} and {value!r}")
        wanted[ref][field] = value
    return wanted


def project_names(files) -> dict:
    """Most used field name per role in this design, for fields that have to be added."""
    counts = {role: Counter() for role in ROLE_DEFAULT}
    for path in files:
        for symbol in parse(read_exact(path)).children("symbol"):
            for prop in symbol.children("property"):
                s = prop.strings()
                if len(s) >= 2 and s[1][1].strip() and (role := role_of(s[0][1])):
                    counts[role][s[0][1]] += 1
    return {role: (c.most_common(1)[0][0] if c else ROLE_DEFAULT[role]) for role, c in counts.items()}


def plan(project, wanted: dict):
    """(plans, lines, change count). Raises ValueError for references not in the design."""
    files = design_files(root_schematic(project))
    names = project_names(files)
    plans, lines, seen = [], [], set()
    for path in files:
        text = read_exact(path)
        newline = "\r\n" if "\r\n" in text else "\n"
        edits, notes = [], []
        for symbol in parse(text).children("symbol"):
            refs = symbol_refs(symbol) & set(wanted)
            if not refs:
                continue
            ref = sorted(refs)[0]
            seen |= refs
            props = [(p, p.strings()) for p in symbol.children("property")]
            props = [s for _p, s in props if len(s) >= 2]
            for field, value in wanted[ref].items():
                role = role_of(field)
                if role:
                    targets = [s for s in props if key(s[0][1]) in IDENTITY_ALIASES[role]]
                else:
                    targets = [s for s in props if s[0][1] == field] or [s for s in props if key(s[0][1]) == key(field)]
                if not targets:
                    # generic MPN / Manufacturer: the project's own spelling; a spelling the owner typed: that one
                    generic = role and key(field) == key(ROLE_DEFAULT[role])
                    name = names[role] if generic else field
                    edits.append(new_property(text, symbol, name, value, newline))
                    notes.append(f"  add  {ref}: {name} = {value!r} (new hidden field)")
                    continue
                for s in targets:
                    if s[1][1] == value:
                        notes.append(f"  same {ref}: {s[0][1]} = {value!r}")
                        continue
                    edits.append((s[1][2], s[1][3], quote(value)))
                    notes.append(f"  set  {ref}: {s[0][1]} {s[1][1]!r} -> {value!r}")
                    if key(field) in {"footprint", "value"}:
                        notes.append(f"       {ref}: {s[0][1]} changed: run Update PCB from Schematic (F8) in KiCad")
        if notes:
            lines += [str(path), *notes]
        if edits:
            plans.append((path, text, edits))
    missing = sorted(set(wanted) - seen)
    if missing:
        raise ValueError(f"Not in the schematic: {', '.join(missing)}. Nothing was written")
    return plans, lines, sum(len(e) for _, _, e in plans)


def project_lock(project) -> Path:
    root = root_schematic(project)
    return root.with_name(f"~{root.stem}.kicad_pro.lck")


def run(args) -> int:
    assignments = [parse_assignment(a) for a in args.assignments]
    if args.csv:
        assignments += read_csv(args.csv)
    if not assignments:
        raise ValueError("Nothing to set: give REF.FIELD=VALUE arguments or --csv FILE")
    plans, lines, total = plan(args.project, wanted_from(assignments))
    print("\n".join(lines))
    if not args.apply:
        print(f"\nPreview only: {total} change(s) in {len(plans)} file(s). Re-run with --apply to write.")
        return 0
    if not plans:
        print("\nNothing to change.")
        return 0
    if project_lock(args.project).exists():
        raise ValueError(f"KiCad has the project open ({project_lock(args.project).name}); close it first")
    check_locks(plans)
    stamp = write_plans(plans, args.backup)
    kept = f"; backups *.bak-{stamp}" if stamp else ""
    print(f"\nWrote {total} change(s) in {len(plans)} file(s){kept}. Review with `git diff`, then run the checks again.")
    return 0


def add_command(sub) -> None:
    c = sub.add_parser("set-fields", help="Set symbol fields by reference, e.g. IC2.MPN=... (preview; --apply writes)")
    c.add_argument("project", help="project folder, .kicad_pro, or root .kicad_sch (sub-sheets are followed)")
    c.add_argument("assignments", nargs="*", metavar="REF.FIELD=VALUE",
                   help="MPN and Manufacturer mean the role (every alias field); other names are exact fields")
    c.add_argument("--csv", help="CSV with a Reference column and one column per field")
    c.add_argument("--apply", action="store_true", help="write the changes (default: preview only)")
    c.add_argument("--backup", action="store_true", help="also keep *.kicad_sch.bak-<time> copies of changed files")
