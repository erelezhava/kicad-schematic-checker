"""Sort KiCad ERC findings by what has to change: the circuit, the symbol library, or nothing.

KiCad lists every finding in one flat list. On the first real board (Carrier_Board, 367 findings)
about half of the 68 errors were symbol pin types (GND pins marked Power output, mounting holes
with an Input pin), not circuit problems, and the three real open connections were warnings.
This sorts each finding into a category with the fix that usually applies. It is a reading aid:
the categories come from the finding type and the pin names KiCad prints, never from the circuit's
intent, so every row stays something to look at.
"""

from __future__ import annotations

import re

CATEGORIES = {  # key: (title, what to do)
    "open": ("Open or dangling connections",
             "Connect the pin or wire, or place a no-connect flag if it is unused on purpose"),
    "naming": ("Net names",
               "Same name on a local and a global label, or two names on one net. nets.md lists the ones that "
               "really split a net"),
    "power_flag": ("Power nets without a source",
                   "The rail has no Power output pin in the schematic (it comes in through a connector or a passive "
                   "path). Add a PWR_FLAG where it enters"),
    "pin_type": ("Symbol pin types",
                 "Fix the pin's electrical type in the symbol library, then update the symbols: the circuit is "
                 "usually fine"),
    "library": ("Library links", "Symbol or footprint library tables, or symbols that differ from the library copy. "
                "No effect on the netlist"),
    "flags": ("Unused no-connect flags", "Remove the flag or move it onto the pin"),
    "other": ("Other", "See KiCad's description"),
}
ORDER = ["open", "power_flag", "pin_type", "naming", "library", "flags", "other"]

OPEN = {"pin_not_connected", "unconnected_wire_endpoint", "wire_dangling", "label_dangling", "isolated_pin_label",
        "global_label_dangling", "hier_label_mismatch", "no_connect_connected", "bus_entry_needed",
        "net_not_bus_member", "bus_to_net_conflict", "different_unit_net", "missing_unit", "missing_power_pin",
        "missing_input_pin", "missing_bidi_pin", "pin_not_driven"}
NAMING = {"same_local_global_label", "multiple_net_names", "similar_labels", "similar_power", "similar_label_and_power",
          "label_multiple_wires"}
LIBRARY = {"lib_symbol_issues", "lib_symbol_mismatch", "footprint_link_issues", "footprint_filter",
           "simulation_model_issue", "unresolved_variable"}

PIN = re.compile(r"Symbol (\S+) Pin (\S+) \[(?:([^,\]]*), )?([^,\]]+), [^\]]*\]")
GROUND_NAME = re.compile(r"^(?:[ADP]?GND\w*|VSS\w*|EPAD|EP|PAD|THERMAL\w*|TAB|SHIELD|0V)$", re.IGNORECASE)
NO_ELECTRICAL = re.compile(r"^(?:H|MH|MK|TP|FID|LOGO|REF\*\*)\d*", re.IGNORECASE)


def pins(finding):
    """[(ref, pin, name, type)] from KiCad's item descriptions."""
    out = []
    for item in finding.get("items", []):
        m = PIN.search(item.get("description", ""))
        if m:
            ref, pin, name, kind = m.groups()
            out.append((ref, pin, (name or "").strip(), kind.strip()))
    return out


def classify(finding) -> tuple[str, str]:
    """(category, hint for this finding)."""
    kind = finding.get("type", "")
    items = pins(finding)
    if kind == "pin_not_driven" and items and all(NO_ELECTRICAL.match(r) for r, *_ in items):
        ref = items[0][0]
        return "pin_type", f"{ref} is a mounting hole / test point with an Input pin: make the pin Passive"
    if kind in OPEN:
        return "open", ""
    if kind in NAMING:
        return "naming", ""
    if kind in LIBRARY:
        return "library", ""
    if kind == "no_connect_dangling":
        return "flags", ""
    if kind == "power_pin_not_driven":
        if items and all(r.startswith("#") for r, *_ in items):
            return "power_flag", ""
        names = ", ".join(f"{r} {n or p}" for r, p, n, _ in items)
        return "pin_type", (f"{names} is marked Power input but nothing drives it. If it is the part's own output "
                            "(regulator or bias output, switch node), mark it Power output in the symbol; otherwise "
                            "the supply is missing")
    if kind == "pin_to_pin":
        ground = [(r, n) for r, _p, n, t in items if t == "Power output" and GROUND_NAME.match(n or "")]
        if ground:
            return "pin_type", ("Ground / exposed-pad pin marked Power output (" + ", ".join(f"{r} {n}" for r, n in ground)
                                + "): make it Power input or Passive in the symbol")
        if any(r.startswith("#FLG") for r, *_ in items):
            return "pin_type", ("PWR_FLAG on a net that a regulator Output pin drives: remove the flag, or mark the "
                                "regulator's output pin Power output")
        if any(t == "Unspecified" for *_, t in items):
            loose = sorted({f"{r} {n or p}" for r, p, n, t in items if t == "Unspecified"})
            return "pin_type", "Pin type left Unspecified (" + ", ".join(loose[:4]) + "): set it in the symbol"
        types = " and ".join(sorted({t for *_, t in items}))
        return "open", f"{types} pins on one net: two drivers, or a symbol pin type is wrong"
    return "other", ""


def triage(summary: dict) -> dict:
    """Counts per category and severity; every finding gets `category` and `hint`."""
    counts = {key: {"error": 0, "warning": 0} for key in ORDER}
    for finding in summary.get("findings", []):
        category, hint = classify(finding)
        finding["category"], finding["hint"] = category, hint
        severity = "error" if finding.get("severity") == "error" else "warning"
        counts[category][severity] += 1
    summary["triage"] = {k: v for k, v in counts.items() if v["error"] or v["warning"]}
    return summary


def short(summary: dict) -> str:
    """'open connections 42+37, symbol pin types 19+62, ...' (errors+warnings) for summary.md."""
    labels = {"open": "open connections", "power_flag": "power nets without source", "pin_type": "symbol pin types",
              "naming": "net names", "library": "library links", "flags": "unused NC flags", "other": "other"}
    parts = []
    for key in ORDER:
        c = summary.get("triage", {}).get(key)
        if c:
            parts.append(f"{labels[key]} {c['error']}+{c['warning']}")
    return ", ".join(parts)


def markdown(summary: dict) -> str:
    lines = ["# ERC sorted by what to change", "",
             "Sorted from KiCad's finding type and the pin names it prints: a reading aid, not a verdict. "
             "Errors first in each group.", "", "| Group | Errors | Warnings |", "| --- | --- | --- |"]
    for key in ORDER:
        c = summary.get("triage", {}).get(key)
        if c:
            lines.append(f"| {CATEGORIES[key][0]} | {c['error']} | {c['warning']} |")
    for key in ORDER:
        rows = [f for f in summary.get("findings", []) if f.get("category") == key]
        if not rows:
            continue
        rows.sort(key=lambda f: (f.get("severity") != "error", f.get("type", ""), f.get("sheet") or ""))
        lines += ["", f"## {CATEGORIES[key][0]}", "", CATEGORIES[key][1] + ".", "",
                  "| Severity | Type | Sheet | Items | Hint |", "| --- | --- | --- | --- | --- |"]
        for f in rows[:200]:
            items = "; ".join(i.get("description", "") for i in f.get("items", []))
            lines.append("| " + " | ".join(str(v).replace("|", "\\|") for v in
                                            (f.get("severity"), f.get("type"), f.get("sheet") or "", items, f.get("hint") or "")) + " |")
        if len(rows) > 200:
            lines.append(f"| | | | … {len(rows) - 200} more in erc-summary.json | |")
    return "\n".join(lines) + "\n"
