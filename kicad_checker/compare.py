"""Compare two checker reports of one design: what changed in the schematic and in the results.

    python3 -m kicad_checker compare board_report_R0 board_report_R1

Reads 01_schematic/circuit.json (and erc-summary.json, nets.json, the other steps' JSON when present)
of both report folders. Writes compare-<old>.md and .json into the newer folder and prints the summary.
Nothing in the design is read or changed: run it before a commit to see what the commit holds.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from . import nets as nets_check
from .core import read_json, ref_key, write_json
from .description import ref_ranges

COMPARED = ("value", "footprint", "part_number", "manufacturer", "dnp")
STEP_FILES = {"identification": "01_schematic/identification.json", "description": "01_schematic/description.json",
              "digikey": "02_digikey/digikey.json", "mcu_pins": "05_mcu_pins/mcu-pins.json",
              "datasheets": "06_datasheets/datasheets.json"}


def natural(ref: str):
    return ref_key(ref)


def refs_text(refs, limit=40) -> str:
    """R1, R2, R3, R7 -> 'R1–R3, R7'."""
    text = ref_ranges(refs)
    parts = text.split(", ")
    return text if len(parts) <= limit else ", ".join(parts[:limit]) + f", … ({len(set(refs))} parts)"


def load(folder: Path) -> dict:
    folder = Path(folder)
    sch = folder / "01_schematic" if (folder / "01_schematic").is_dir() else folder
    circuit = read_json(sch / "circuit.json")
    data = {"folder": folder, "circuit": circuit}
    data["erc"] = read_json(sch / "erc-summary.json") if (sch / "erc-summary.json").is_file() else None
    data["nets"] = read_json(sch / "nets.json") if (sch / "nets.json").is_file() else nets_check.check(circuit)
    data["steps"] = {}
    for step, rel in STEP_FILES.items():
        path = folder / rel if (folder / rel).is_file() else sch / Path(rel).name
        if path.is_file():
            data["steps"][step] = read_json(path).get("coverage")
    return data


def pin_map(circuit: dict) -> dict:
    return {(n["ref"], n["pin"]): net["name"] for net in circuit.get("nets", []) for n in net.get("nodes", [])}


def connectivity(a: dict, b: dict) -> dict:
    pa, pb = pin_map(a), pin_map(b)
    common = set(pa) & set(pb)
    a_to_b, b_to_a = defaultdict(set), defaultdict(set)
    for pin in common:
        a_to_b[pa[pin]].add(pb[pin])
        b_to_a[pb[pin]].add(pa[pin])
    members_b = defaultdict(list)
    for pin, net in pb.items():
        members_b[net].append(pin)
    members_a = defaultdict(list)
    for pin, net in pa.items():
        members_a[net].append(pin)
    pins = lambda ps: ", ".join(f"{r}.{p}" for r, p in sorted(ps, key=lambda x: (natural(x[0]), natural(x[1]))))
    joined = [{"net": net, "from": sorted(olds), "pins": pins(members_b[net])}
              for net, olds in sorted(b_to_a.items()) if len(olds) > 1]
    split = [{"net": net, "into": sorted(news), "pins": pins(members_a[net])}
             for net, news in sorted(a_to_b.items()) if len(news) > 1]
    renamed = [{"from": old, "to": next(iter(news))} for old, news in sorted(a_to_b.items())
               if len(news) == 1 and next(iter(news)) != old and len(b_to_a[next(iter(news))]) == 1]
    return {"joined": joined, "split": split, "renamed": renamed,
            "pins_added": len(set(pb) - set(pa)), "pins_removed": len(set(pa) - set(pb))}


def parts(a: dict, b: dict) -> dict:
    ca, cb = a["components"], b["components"]
    changes, field_groups = [], defaultdict(list)
    for ref in sorted(set(ca) & set(cb), key=natural):
        x, y = ca[ref], cb[ref]
        same_fields = x.get("fields", {}) == y.get("fields", {})
        for name in COMPARED:
            if x.get(name) != y.get(name):
                change = {"ref": ref, "what": name, "before": x.get(name), "after": y.get(name)}
                if name in ("part_number", "manufacturer") and same_fields:
                    change["read_by_checker"] = True  # same fields, a newer checker reads another field name
                changes.append(change)
        fx, fy = x.get("fields", {}), y.get("fields", {})
        for name in sorted(set(fx) | set(fy)):
            if fx.get(name) == fy.get(name):
                continue
            how = "added" if name not in fx else "removed" if name not in fy else (
                "filled" if not str(fx[name]).strip() else "changed")
            field_groups[(name, how)].append(ref)
    return {"added": sorted(set(cb) - set(ca), key=natural), "removed": sorted(set(ca) - set(cb), key=natural),
            "changes": changes,
            "fields": [{"field": n, "how": h, "refs": r} for (n, h), r in sorted(field_groups.items(), key=lambda kv: -len(kv[1]))]}


def counts_delta(before: dict | None, after: dict | None) -> list[tuple[str, int, int]]:
    before, after = before or {}, after or {}
    return [(k, before.get(k, 0), after.get(k, 0)) for k in sorted(set(before) | set(after))
            if before.get(k, 0) != after.get(k, 0)]


def compare(old_folder, new_folder) -> dict:
    a, b = load(old_folder), load(new_folder)
    checker = [((read_json(f["folder"] / "run.json") if (f["folder"] / "run.json").is_file() else {})
                .get("environment", {}).get("checker_commit")) for f in (a, b)]
    split_a = {s["local_net"]: s for s in a["nets"]["split_nets"]}
    split_b = {s["local_net"]: s for s in b["nets"]["split_nets"]}
    erc_a = (a["erc"] or {}).get("counts") if a["erc"] else None
    erc_b = (b["erc"] or {}).get("counts") if b["erc"] else None
    return {
        "schema_version": 1,
        "old": str(a["folder"]), "new": str(b["folder"]),
        "checker": checker,
        "same_design": Path(a["circuit"].get("source") or "").name == Path(b["circuit"].get("source") or "").name,
        "parts": parts(a["circuit"], b["circuit"]),
        "connectivity": connectivity(a["circuit"], b["circuit"]),
        "split_nets": {"fixed": sorted(set(split_a) - set(split_b)), "new": sorted(set(split_b) - set(split_a)),
                       "still_open": sorted(set(split_a) & set(split_b))},
        "erc": counts_delta(erc_a, erc_b),
        "erc_total": [sum((erc_a or {}).values()), sum((erc_b or {}).values())],
        "steps": {step: counts_delta(a["steps"][step], b["steps"][step])
                  for step in STEP_FILES if a["steps"].get(step) and b["steps"].get(step)},
        "steps_in_one_run": {step: ("old" if a["steps"].get(step) else "new") for step in STEP_FILES
                             if bool(a["steps"].get(step)) != bool(b["steps"].get(step))},
    }


def markdown(report: dict) -> str:
    old, new = Path(report["old"]).name, Path(report["new"]).name
    p, c, s = report["parts"], report["connectivity"], report["split_nets"]
    lines = [f"# {old} → {new}", ""]
    if not report["same_design"]:
        lines += ["**The two reports come from different root schematics.**", ""]
    versions = report.get("checker") or [None, None]
    if all(versions) and versions[0] != versions[1]:
        lines += [f"Checker {versions[0]} → {versions[1]}: result counts can change because the checker changed, "
                  "not the design. Rows marked *read by checker* are fields the newer checker reads; the schematic "
                  "fields themselves are unchanged.", ""]
    lines += ["## Connectivity", ""]
    if not (c["joined"] or c["split"] or c["renamed"] or s["fixed"] or s["new"]):
        lines.append("No connection changed.")
    for item in c["joined"]:
        lines.append(f"- **connected** {' + '.join(item['from'])} → `{item['net']}`: {item['pins']}")
    for item in c["split"]:
        lines.append(f"- **disconnected** `{item['net']}` → {' / '.join(item['into'])}: {item['pins']}")
    if c["renamed"]:
        lines.append("- renamed: " + ", ".join(f"`{r['from']}` → `{r['to']}`" for r in c["renamed"][:30])
                     + (f", … ({len(c['renamed'])})" if len(c["renamed"]) > 30 else ""))
    if s["fixed"] or s["new"] or s["still_open"]:
        lines.append(f"- split nets: {len(s['fixed'])} fixed, {len(s['new'])} new, {len(s['still_open'])} still open"
                     + (f" ({', '.join(s['still_open'])})" if s["still_open"] else ""))
    if c["pins_added"] or c["pins_removed"]:
        lines.append(f"- pins: {c['pins_added']} added, {c['pins_removed']} removed")
    lines += ["", "## Parts", ""]
    if p["added"]:
        lines.append(f"- added: {refs_text(p['added'])}")
    if p["removed"]:
        lines.append(f"- removed: {refs_text(p['removed'])}")
    if p["changes"]:
        lines += ([""] if lines[-1] else []) + ["| Part | What | Before | After |", "| --- | --- | --- | --- |"]
        cell = lambda v: str(v if v not in (None, "") else "—").replace("|", "\\|")
        lines += [f"| {x['ref']} | {x['what']}{' (*read by checker*)' if x.get('read_by_checker') else ''} | "
                  f"{cell(x['before'])} | {cell(x['after'])} |" for x in p["changes"]
                  if x["what"] != "manufacturer" or len(p["changes"]) <= 40]
        moved = sum(1 for x in p["changes"] if x["what"] == "manufacturer")
        if moved and len(p["changes"]) > 40:
            lines.append(f"| {moved} parts | manufacturer | | see field changes below |")
    if p["fields"]:
        lines += ["", "Field changes:", ""]
        lines += [f"- `{g['field']}` {g['how']} on {len(g['refs'])}: {refs_text(g['refs'], 15)}" for g in p["fields"]]
    if not (p["added"] or p["removed"] or p["changes"] or p["fields"]):
        lines.append("No part or field changed.")
    lines += ["", "## Results", ""]
    total = report["erc_total"]
    lines.append(f"- ERC findings: {total[0]} → {total[1]}"
                 + ("" if not report["erc"] else ": " + ", ".join(f"{k} {a}→{b}" for k, a, b in report["erc"])))
    for step, delta in report["steps"].items():
        if delta:
            lines.append(f"- {step}: " + ", ".join(f"{k} {a}→{b}" for k, a, b in delta))
        else:
            lines.append(f"- {step}: unchanged")
    for step, which in report.get("steps_in_one_run", {}).items():
        lines.append(f"- {step}: ran only in {old if which == 'old' else new}, not compared")
    return "\n".join(lines) + "\n"


def run(args) -> int:
    report = compare(args.old, args.new)
    text = markdown(report)
    out = Path(args.output) if args.output else Path(args.new) / f"compare-{Path(args.old).name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    write_json(out.with_suffix(".json"), report)
    print(text)
    print(f"Written: {out}")
    return 0


def add_command(sub) -> None:
    c = sub.add_parser("compare", help="Compare two report folders of one design: connections, parts, fields, results")
    c.add_argument("old", help="older report folder (e.g. board_report_R0)")
    c.add_argument("new", help="newer report folder (e.g. board_report_R1)")
    c.add_argument("--output", help="Markdown file to write (default: <new>/compare-<old>.md, plus .json)")
