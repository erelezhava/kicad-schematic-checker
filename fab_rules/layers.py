"""Rule layers: a fab profile, an optional design class and house rules.

Each layer is a JSON file keyed by the requirement IDs in requirements.json. The fab profile says
what one fabricator can build; the design class (IPC Class 2 / 3) and the house rules can only make
a 'min' or 'max' requirement stricter, and the house file adds the company's own practice. The
merged result has the same shape as a fab profile, so the generator and the preflight read one dict.
Missing optional values are not invented: the checks that need them are skipped and listed.
"""

from __future__ import annotations

import copy
import fnmatch
import json
from pathlib import Path

HERE = Path(__file__).parent
FABS_DIR, CLASSES_DIR, HOUSE_DIR = HERE / "fabs", HERE / "classes", HERE / "house"
SCHEMA_PATH = HERE / "requirements.json"
DEFAULT_FAB = "jlcpcb"
DEFAULT_HOUSE = "default"
MERGEABLE = ("min", "max", "min_table")


def schema() -> dict:
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)["requirements"]


def available_fabs() -> list[str]:
    return sorted(p.stem for p in FABS_DIR.glob("*.json"))


def _resolve(name: str | Path, folder: Path, what: str, aliases: dict | None = None) -> Path:
    text = str(name)
    text = (aliases or {}).get(text.lower(), text)
    path = Path(text)
    if path.suffix == ".json" and path.is_file():
        return path
    candidate = folder / f"{text}.json"
    if candidate.is_file():
        return candidate
    known = sorted(p.stem for p in folder.glob("*.json"))
    raise ValueError(f"unknown {what} '{name}': use one of {known} or a path to a .json file")


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _flatten(data: dict, tables: set[str], prefix: str = "") -> dict[str, object]:
    out = {}
    for key, value in data.items():
        if key.startswith("_") or (not prefix and key in ("fab", "layer", "clauses")):
            continue
        rid = f"{prefix}{key}"
        if isinstance(value, dict) and rid not in tables:
            out.update(_flatten(value, tables, rid + "."))
        else:
            out[rid] = value
    return out


def _tables(sch: dict) -> set[str]:
    return {rid for rid, r in sch.items() if r["kind"] == "min_table"} | {
        "board_size.max", "board_size.max_note", "bga.pitch_guide"}


def _set(data: dict, rid: str, value) -> None:
    *parents, leaf = rid.split(".")
    for p in parents:
        data = data.setdefault(p, {})
    data[leaf] = value


def get(caps: dict, rid: str, default=None):
    """Value of a requirement ID; table entries are written id[key], e.g. trace_space.multilayer_inner[0.5]."""
    key = None
    if rid.endswith("]") and "[" in rid:
        rid, key = rid[:-1].split("[", 1)
    node = caps
    for part in rid.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    if key is not None:
        return node.get(key, default) if isinstance(node, dict) else default
    return node


def has(caps: dict, *rids: str) -> bool:
    return all(get(caps, r) is not None for r in rids)


def meta(caps: dict) -> dict:
    return caps.get("_meta") or {"fab": {"id": DEFAULT_FAB, "name": "the fab", "short": "Fab"},
                                 "sources": {}, "layers": [], "not_checked": [], "looser": []}


def fab_short(caps: dict) -> str:
    return meta(caps)["fab"]["short"]


def source(caps: dict, *patterns: str) -> str:
    """Label of the layer that set these requirements ('JLC', 'IPC C3', 'House')."""
    m = meta(caps)
    found = []
    for rid, label in m["sources"].items():
        if any(fnmatch.fnmatchcase(rid, p) for p in patterns) and label not in found:
            found.append(label)
    other = [label for label in found if label != m["fab"]["short"]]
    return "/".join(other) if other else m["fab"]["short"]


def load_layer(kind: str, name: str | Path) -> dict:
    folder = {"fab": FABS_DIR, "class": CLASSES_DIR, "house": HOUSE_DIR}[kind]
    aliases = {"2": "ipc-class2", "3": "ipc-class3", "class2": "ipc-class2", "class3": "ipc-class3"} \
        if kind == "class" else None
    path = _resolve(name, folder, {"fab": "fab", "class": "design class", "house": "house rules"}[kind], aliases)
    data = _read(path)
    data.setdefault("_path", str(path))
    return data


def load_rules(fab: str | Path = DEFAULT_FAB, design_class: str | Path | None = None,
               house: str | Path | None = DEFAULT_HOUSE) -> dict:
    """Merged requirements with '_meta' (fab, layers, sources, not_checked, looser)."""
    sch = schema()
    tables = _tables(sch)
    fab_data = load_layer("fab", fab)
    info = fab_data.get("fab") or {}
    for key in ("id", "name", "short"):
        if not info.get(key):
            raise ValueError(f"fab profile {fab_data['_path']}: 'fab.{key}' is missing")
    values = _flatten(fab_data, tables)
    unknown = sorted(set(values) - set(sch))
    if unknown:
        raise ValueError(f"fab profile {info['id']}: unknown requirement IDs {unknown} (see requirements.json)")
    wrong = sorted(r for r in values if sch[r]["kind"] == "house")
    if wrong:
        raise ValueError(f"fab profile {info['id']}: {wrong} are house-rule IDs, put them in a house file")
    missing = sorted(r for r, s in sch.items() if s["required"] and r not in values)
    if missing:
        raise ValueError(f"fab profile {info['id']}: required requirement IDs missing: {missing}")

    caps = {k: copy.deepcopy(v) for k, v in fab_data.items() if k not in ("fab", "_path")}
    sources = {}
    for rid, value in values.items():
        if isinstance(value, dict) and sch[rid]["kind"] == "min_table":
            for k in value:
                sources[f"{rid}[{k}]"] = info["short"]
        else:
            sources[rid] = info["short"]
    layers = [{"kind": "fab", "id": info["id"], "name": info["name"], "short": info["short"],
               "file": fab_data["_path"], "source": info.get("source"), "snapshot": info.get("snapshot")}]
    looser: list[str] = []

    for kind, name in (("class", design_class), ("house", house)):
        if name is None or str(name).lower() == "none":
            continue
        data = load_layer(kind, name)
        lay = data.get("layer") or {}
        short = lay.get("short") or ("Class" if kind == "class" else "House")
        entries = _flatten(data, tables)
        bad = sorted(r for r in entries if r not in sch)
        if bad:
            raise ValueError(f"{kind} file {data['_path']}: unknown requirement IDs {bad}")
        bad = sorted(r for r in entries if sch[r]["kind"] not in MERGEABLE + ("house",))
        if bad:
            raise ValueError(f"{kind} file {data['_path']}: {bad} describe the fab's process and belong "
                             "in a fab profile only")
        if kind == "class":
            bad = sorted(r for r in entries if sch[r]["kind"] == "house")
            if bad:
                raise ValueError(f"class file {data['_path']}: {bad} are house-rule IDs")
        applied = 0
        for rid, value in entries.items():
            k = sch[rid]["kind"]
            if k == "min_table":
                if not isinstance(value, dict):
                    raise ValueError(f"{kind} file: {rid} must map copper weights to values")
                table = get(caps, rid) or {}
                for oz, v in value.items():
                    if oz not in table:
                        continue  # the fab does not offer this copper weight
                    entry = f"{rid}[{oz}]"
                    if v > table[oz]:
                        table[oz] = v
                        sources[entry] = short
                        applied += 1
                    elif v < table[oz]:
                        looser.append(f"{short} {entry} = {v:g} is looser than {sources[entry]} "
                                      f"{table[oz]:g}; {sources[entry]} value kept")
                continue
            if type(value) not in (int, float) and k != "house":
                raise ValueError(f"{kind} file: {rid} must be a number in mm")
            current = get(caps, rid)
            stricter = (current is None or k == "house" or (k == "min" and value > current)
                        or (k == "max" and value < current))
            if stricter:
                _set(caps, rid, value)
                sources[rid] = short
                applied += 1
            elif value != current:
                looser.append(f"{short} {rid} = {value:g} is looser than {sources[rid]} {current:g}; "
                              f"{sources[rid]} value kept")
        layers.append({"kind": kind, "id": lay.get("id", Path(data["_path"]).stem), "name": lay.get("name", short),
                       "short": short, "file": data["_path"], "values": len(entries), "applied": applied})

    not_checked = sorted(r for r, s in sch.items() if get(caps, r) is None and s["kind"] != "house")
    caps["_meta"] = {"fab": {**info, "file": fab_data["_path"]}, "layers": layers, "sources": sources,
                     "not_checked": not_checked, "looser": looser}
    return caps
