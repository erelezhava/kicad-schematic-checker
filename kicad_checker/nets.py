"""Connectivity checks on the exported netlist that ERC reports only as warnings.

Split nets: a local label and a global label with the same name are two different nets in KiCad.
ERC lists this as `same_local_global_label`, one warning among hundreds, but the result is an open
connection (on the first real board: all eight Ethernet MDI lines and an I2C bus). Reported as fail.

Named single-pin nets: a net that carries a label name but reaches only one pin. Often an unused
connector or SoM pin labelled for documentation, sometimes the far end of a broken connection.
Reported as needs_review, grouped by part, never as a verdict.
"""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path

from .core import write_json

SETTINGS_SUFFIX = ".checker.json"


def project_settings(circuit: dict) -> dict:
    """<project>.checker.json next to the root schematic, e.g. Carrier_Board.checker.json:
    {"single_pin_ok": {"parts": ["J1", "J2", "J3"], "nets": ["CAM_*"]}}"""
    source = circuit.get("source")
    if not source:
        return {}
    path = Path(source).with_name(Path(source).stem + SETTINGS_SUFFIX)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    data["_path"] = str(path)
    return data

AUTO_PREFIXES = ("Net-(", "unconnected-(")


def _auto(name: str) -> bool:
    return not name or name.startswith(AUTO_PREFIXES)


def _pins(net: dict) -> list[str]:
    out = []
    for node in net.get("nodes", []):
        pin, function = node["pin"], node.get("pinfunction") or ""
        if function.endswith("_" + pin):  # KiCad's netlist writes pin functions as <name>_<number>
            function = function[: -len(pin) - 1]
        out.append(f"{node['ref']}.{pin}" + (f" ({function})" if function and function != pin else ""))
    return out


def check(circuit: dict, settings: dict | None = None) -> dict:
    ok = (settings or {}).get("single_pin_ok") or {}
    ok_parts, ok_nets = set(ok.get("parts", [])), list(ok.get("nets", []))
    nets = circuit.get("nets", [])
    global_nets = {n["name"]: n for n in nets if n.get("name") and not n["name"].startswith("/") and not _auto(n["name"])}
    split, single = [], []
    for net in nets:
        name = net.get("name") or ""
        if _auto(name):
            continue
        if name.startswith("/"):
            short = name.rsplit("/", 1)[-1]
            other = global_nets.get(short)
            if short and other is not None:
                split.append({"status": "fail", "local_net": name, "local_pins": _pins(net),
                              "global_net": short, "global_pins": _pins(other),
                              "reason": f"Local label {name!r} and global label {short!r} have the same name but are "
                                        "different nets: these pins are not connected. Use one label type for both"})
    in_split = {s["local_net"] for s in split} | {s["global_net"] for s in split}
    for net in nets:
        name = net.get("name") or ""
        if _auto(name) or name in in_split:  # a split net's one-pin sides are already a fail
            continue
        if len(net.get("nodes", [])) == 1:
            node = net["nodes"][0]
            allowed = node["ref"] in ok_parts or any(fnmatch.fnmatchcase(name.rsplit("/", 1)[-1], p) for p in ok_nets)
            single.append({"status": "info" if allowed else "needs_review", "net": name, "ref": node["ref"],
                           "pin": _pins(net)[0]})
    allowed = [i for i in single if i["status"] == "info"]
    single = [i for i in single if i["status"] != "info"]
    by_part: dict[str, list[dict]] = {}
    for item in single:
        by_part.setdefault(item["ref"], []).append(item)
    allowed_by_part: dict[str, int] = {}
    for item in allowed:
        allowed_by_part[item["ref"]] = allowed_by_part.get(item["ref"], 0) + 1
    return {
        "schema_version": 1,
        "scope": "Exported netlist of the default assembly. Split nets are open connections; single-pin named nets are leads.",
        "circuit_netlist_sha256": circuit.get("netlist_sha256"),
        "coverage": {"split_nets": len(split), "single_pin_nets": len(single)},
        "split_nets": split,
        "single_pin_nets": single,
        "single_pin_by_part": {ref: len(items) for ref, items in sorted(by_part.items(), key=lambda kv: -len(kv[1]))},
        "single_pin_allowed": {"count": len(allowed), "by_part": allowed_by_part,
                               "settings": (settings or {}).get("_path")},
    }


def markdown(report: dict) -> str:
    def cell(value):
        return str(value or "—").replace("|", "\\|")

    lines = ["# Net connectivity", "", report["scope"], "",
             f"- split nets (fail): {report['coverage']['split_nets']}",
             f"- named nets with one pin (needs_review): {report['coverage']['single_pin_nets']}"]
    if report["split_nets"]:
        lines += ["", "## Split nets: local and global label with the same name", "",
                  "KiCad treats these as two nets. Make both labels global, or connect through a hierarchical sheet pin.", "",
                  "| Local net | Its pins | Global net | Its pins |", "| --- | --- | --- | --- |"]
        for item in report["split_nets"]:
            lines.append("| " + " | ".join(cell(v) for v in (item["local_net"], ", ".join(item["local_pins"]),
                                                             item["global_net"], ", ".join(item["global_pins"]))) + " |")
    allowed = report.get("single_pin_allowed") or {}
    if allowed.get("count"):
        lines += ["", f"{allowed['count']} more single-pin nets are marked fine in `{Path(allowed['settings']).name}` "
                      "and not listed: " + ", ".join(f"{r} {n}" for r, n in allowed["by_part"].items())]
    if report["single_pin_nets"]:
        lines += ["", "## Named nets that reach only one pin", "",
                  "Fine for a labelled, unused connector or module pin; otherwise the other end is missing. "
                  "Parts or nets that are fine this way can be listed in `<project>.checker.json` "
                  '(`{"single_pin_ok": {"parts": ["J1"], "nets": ["CAM_*"]}}`).', "",
                  "| Part | Count | Nets |", "| --- | --- | --- |"]
        grouped: dict[str, list[str]] = {}
        for item in report["single_pin_nets"]:
            grouped.setdefault(item["ref"], []).append(f"{item['net']} ({item['pin'].split('.', 1)[1]})")
        for ref, count in report["single_pin_by_part"].items():
            names = grouped[ref]
            shown = ", ".join(names[:12]) + (f", … {len(names) - 12} more" if len(names) > 12 else "")
            lines.append(f"| {cell(ref)} | {count} | {cell(shown)} |")
    return "\n".join(lines) + "\n"


def write(circuit: dict, out) -> dict:
    report = check(circuit, project_settings(circuit))
    write_json(out / "nets.json", report)
    (out / "nets.md").write_text(markdown(report), encoding="utf-8")
    c = report["coverage"]
    print(f"Net connectivity: split nets={c['split_nets']} (open connections), named single-pin nets={c['single_pin_nets']}")
    return report
