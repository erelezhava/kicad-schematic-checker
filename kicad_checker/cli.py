import argparse
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__, datasheets, digikey
from . import compare, cubemx, erc_triage, fill, library_part, nets, pinout, setfields
from . import run as run_all
from .sourcing import cli as sourcing_cli
from .sourcing import bom as sourcing_bom
from .sourcing import inventory_cli as sourcing_inventory
from .sourcing import partslist as sourcing_partslist
from .schematic import design_files
from .description import description_audit, description_markdown, owner_actions, owner_actions_markdown
from .core import digest, erc_summary, identification, identification_markdown, markdown, parse_netlist, read_json, review, write_json


log = logging.getLogger("kicad_checker")


def new_output(path):
    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=False)
    return path


MIN_KICAD = 8  # `kicad-cli sch erc` exists from KiCad 8 on


def check_kicad_version(version: str, executable) -> None:
    match = re.match(r"\s*(\d+)\.", version or "")
    if match and int(match.group(1)) < MIN_KICAD:
        raise ValueError(f"{executable} is KiCad {version.strip()}; the checker needs KiCad {MIN_KICAD} or newer "
                         f"(KiCad 10 recommended; older kicad-cli has no ERC). Point KICAD_CLI at a newer kicad-cli")


def run_kicad(executable, args):
    start = time.monotonic()
    log.info("exec: %s %s", executable, " ".join(args))
    result = subprocess.run([executable, *args], capture_output=True, text=True, timeout=120)
    log.info("exit %s after %.1f s", result.returncode, time.monotonic() - start)
    for name, text in (("stdout", result.stdout), ("stderr", result.stderr)):
        if text.strip():
            log.debug("%s:\n%s", name, text.rstrip())
    if result.returncode:
        raise ValueError(f"KiCad command failed ({result.returncode}): {result.stderr or result.stdout}")
    return result.stdout.strip()


def write_identification(circuit, out):
    """Default metadata audits written by extract/import: identification, description, owner actions."""
    report = identification(circuit)
    write_json(out / "identification.json", report)
    (out / "identification.md").write_text(identification_markdown(report), encoding="utf-8")
    described = description_audit(circuit)
    write_json(out / "description.json", described)
    (out / "description.md").write_text(description_markdown(described), encoding="utf-8")
    print("Component identification: " + ", ".join(f"{s}={n}" for s, n in report["coverage"].items()))
    print("Component description: " + ", ".join(f"{s}={n}" for s, n in described["coverage"].items()))
    nets.write(circuit, out)
    write_owner_actions(report, described, out)


def write_owner_actions(identified, described, out, digikey_report=None):
    actions = owner_actions(identified, described, digikey_report)
    (out / "owner-actions.md").write_text(owner_actions_markdown(actions), encoding="utf-8")
    if actions:
        print(f"Owner actions: {len(actions)} components need fields filled or corrected — see {out / 'owner-actions.md'}")


def extract(args, allow_inside_project=False):
    """allow_inside_project: only for `run`, which writes <project>_report_R<n>/ next to the project."""
    source = Path(args.project).resolve()
    if source.suffix == ".kicad_pro":
        source = source.with_suffix(".kicad_sch")
    if source.suffix != ".kicad_sch" or not source.is_file():
        raise ValueError("Provide a root .kicad_sch or matching .kicad_pro file")
    output = Path(args.output).resolve()
    if output == source.parent or (source.parent in output.parents and not allow_inside_project):
        raise ValueError("Choose an output directory outside the source project")
    from refplane.cli import find_kicad_cli  # the one finder: KICAD_CLI, PATH, usual install folders
    executable = find_kicad_cli()
    if not executable:
        raise ValueError("kicad-cli not found: install KiCad and put kicad-cli on PATH, or set the KICAD_CLI "
                         "environment variable to its full path")
    # Record the active design (root sheet, referenced sub-sheets, project file) to detect
    # edits during extraction and stale reviews. KiCad's .history copies are not the design.
    inputs = design_files(source)
    if source.with_suffix(".kicad_pro").is_file():
        inputs.append(source.with_suffix(".kicad_pro"))
    hashes = {str(p): digest(p) for p in inputs}
    with tempfile.TemporaryDirectory(prefix="kicad-review-") as tmp:
        tmp = Path(tmp)
        version = run_kicad(executable, ["version"])
        check_kicad_version(version, executable)
        run_kicad(executable, ["sch", "export", "netlist", "--format", "kicadxml", "--output", str(tmp / "netlist.xml"), str(source)])
        run_kicad(executable, ["sch", "erc", "--format", "json", "--severity-all", "--output", str(tmp / "erc.json"), str(source)])
        if any(digest(p) != sha for p, sha in hashes.items()):
            raise ValueError("Project changed during extraction; save it and retry")
        circuit = parse_netlist(tmp / "netlist.xml")
        circuit["project_inputs"] = hashes
        circuit["extraction_version"] = version
        circuit["scope"] = "Saved default assembly only. Nets are not collapsed across components. ERC uses project settings and installed libraries."
        summary = erc_triage.triage(erc_summary(read_json(tmp / "erc.json")))
        out = new_output(output)
        shutil.copy2(tmp / "netlist.xml", out / "netlist.xml")
        shutil.copy2(tmp / "erc.json", out / "erc.json")
        write_json(out / "circuit.json", circuit)
        write_json(out / "erc-summary.json", summary)
        (out / "erc.md").write_text(erc_triage.markdown(summary), encoding="utf-8")
        write_identification(circuit, out)
        print(f"Extracted {len(circuit['components'])} components and {len(circuit['nets'])} nets with KiCad {version}.")
        print(f"ERC: {len(summary['findings'])} findings ({erc_triage.short(summary)}); "
              f"{len(summary['ignored_checks'])} disabled check categories.")
        print(f"Saved to {out}")
    return 0


def _utf8_console():
    """Reports use characters such as ≥, µ and →. A console or pipe with a legacy code page
    (Windows cp1252) must not turn them into a crash."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # a replaced stream (tests, the run log tee): leave it alone


def main(argv=None):
    _utf8_console()
    parser = argparse.ArgumentParser(description=f"KiCad schematic checker v{__version__} — portable evidence-based review")
    parser.add_argument("--version", action="version", version=f"kicad-schematic-checker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("generate-part", help="Generate a draft symbol, IPC-7351B or manufacturer SMD footprint and 3D model")
    command.add_argument("spec")
    command.add_argument("--output", required=True, help="New directory for the library part and review.md")
    command.add_argument("--library", help="Library nickname for the .pretty/.kicad_sym/.3dshapes names (default: spec id)")
    command.add_argument("--model-dir", help="3D model folder written into the footprint (default: ${KIPRJMOD}/<library>.3dshapes)")
    command.add_argument("--model-var", help="KiCad path variable for a shared library: the model path becomes ${VAR}/<library>.3dshapes")
    command.add_argument("--preview", action="store_true", help="Check the files with kicad-cli and export SVG previews")
    pinout.add_command(sub)
    sourcing_cli.add_commands(sub)
    sourcing_bom.add_command(sub)
    sourcing_inventory.add_command(sub)
    sourcing_partslist.add_command(sub)
    run_all.add_command(sub)
    fill.add_command(sub)
    setfields.add_command(sub)
    compare.add_command(sub)
    cubemx.add_command(sub)
    command = sub.add_parser("extract", help="Export saved project connectivity and ERC without editing the design")
    command.add_argument("project")
    command.add_argument("--output", required=True, help="New directory outside the source project")
    command = sub.add_parser("import-netlist", help="Import an existing KiCad XML netlist (offline snapshot)")
    command.add_argument("netlist")
    command.add_argument("--output", required=True)
    command = sub.add_parser("review", help="Evaluate all supplied rules and produce JSON and Markdown")
    command.add_argument("circuit")
    command.add_argument("--rules", required=True)
    command.add_argument("--evidence", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--snapshot", action="store_true", help="Explicitly review a saved snapshot without verifying live project hashes")
    command.add_argument("--docs-root", help="Resolve relative source.path values against this folder instead of the rules/evidence file folders")
    command.add_argument("--digikey-cache", help="Also cross-check against cached DigiKey data in this folder (run digikey-fetch first)")
    command = sub.add_parser("digikey-fetch", help="Look up every MPN of a circuit on DigiKey and cache the results (needs credentials)")
    command.add_argument("circuit")
    command.add_argument("--cache", default=str(digikey.DEFAULT_CACHE), help=f"Cache folder (default {digikey.DEFAULT_CACHE})")
    command.add_argument("--refresh", action="store_true", help="Query again even when a cached entry exists")
    command.add_argument("--max-age", type=float, default=digikey.MAX_AGE_DAYS, metavar="DAYS",
                         help=f"Ask again for cached answers older than this (default {digikey.MAX_AGE_DAYS}; 0 = keep any age)")
    command = sub.add_parser("datasheet-fetch", help="Find each part's datasheet: project docs first, shared cache, then download")
    command.add_argument("circuit")
    command.add_argument("--output", required=True)
    command.add_argument("--docs", action="append", help="Document folder to search (repeatable); default: docs/, Docs/, datasheets/ next to the root schematic")
    command.add_argument("--cache", default=str(datasheets.DEFAULT_CACHE), help=f"Shared PDF cache (default {datasheets.DEFAULT_CACHE})")
    command.add_argument("--digikey-cache", default=str(digikey.DEFAULT_CACHE), help="DigiKey cache with datasheet URLs")
    command.add_argument("--all", action="store_true", help="Include R/C/L parts too")
    command.add_argument("--offline", action="store_true", help="Never download; use project docs and cache only")
    command.add_argument("--save-to", metavar="PROJECT_DIR",
                         help="Copy found PDFs to PROJECT_DIR/datasheets/<MPN>.pdf and list missing ones in "
                              "PROJECT_DIR/datasheets/missed/MISSED.md (run does this for the project by default)")
    command = sub.add_parser("digikey-check", help="Compare cached DigiKey data with the schematic (offline)")
    command.add_argument("circuit")
    command.add_argument("--cache", default=str(digikey.DEFAULT_CACHE))
    command.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "generate-part":
            return library_part.generate(args.spec, args.output, args.library, args.model_dir, args.preview, args.model_var)
        if args.command == "import-pinout":
            return pinout.run(args)
        if args.command == "run":
            return run_all.run(args)
        if args.command == "fill-manufacturer":
            return fill.run(args)
        if args.command == "set-fields":
            return setfields.run(args)
        if args.command == "compare":
            return compare.run(args)
        if args.command == "mcu-pins":
            return cubemx.run(args)
        if args.command == "parts-list":
            return sourcing_partslist.run(args)
        if args.command == "inventory-check":
            return sourcing_inventory.run(args)
        if args.command == "parts-bom":
            return sourcing_bom.run(args)
        if args.command in ("parts-search", "parts-stock"):
            return sourcing_cli.run(args)
        if args.command == "extract":
            return extract(args)
        if args.command == "import-netlist":
            circuit = parse_netlist(args.netlist)
            circuit["scope"] = "Imported offline netlist; no live project freshness guarantee or ERC report."
            out = new_output(args.output)
            write_json(out / "circuit.json", circuit)
            write_identification(circuit, out)
            print(f"Imported {len(circuit['components'])} components to {out}")
            return 0
        if args.command == "digikey-fetch":
            circuit = read_json(args.circuit)
            client = digikey.DigiKeyClient(*digikey.load_credentials())
            summary = digikey.fetch(circuit, Path(args.cache), client, refresh=args.refresh, max_age_days=args.max_age)
            print(f"DigiKey: fetched={summary['fetched']}, already cached={summary['cached']}, errors={summary['errors']}"
                  + (f", not asked (rate limit)={summary['not_attempted']}" if summary["not_attempted"] else "")
                  + f"; cache {Path(args.cache).resolve()}")
            return 3 if summary["errors"] else 0
        if args.command == "datasheet-fetch":
            circuit = read_json(args.circuit)
            report = datasheets.find_datasheets(circuit, Path(args.cache), Path(args.digikey_cache),
                                                [Path(d) for d in args.docs] if args.docs else None,
                                                include_passives=args.all, offline=args.offline)
            if args.save_to:
                datasheets.save_to_project(report, Path(args.save_to))
            out = new_output(args.output)
            write_json(out / "datasheets.json", report)
            (out / "datasheets.md").write_text(datasheets.datasheets_markdown(report), encoding="utf-8")
            print("Datasheets: " + ", ".join(f"{s}={n}" for s, n in report["coverage"].items()))
            print(f"Report: {out / 'datasheets.md'}")
            return 0 if report["coverage"]["found"] == len(report["results"]) else 2
        if args.command == "digikey-check":
            circuit = read_json(args.circuit)
            report = digikey.digikey_audit(circuit, Path(args.cache))
            out = new_output(args.output)
            write_json(out / "digikey.json", report)
            (out / "digikey.md").write_text(digikey.digikey_markdown(report), encoding="utf-8")
            write_owner_actions(identification(circuit), description_audit(circuit), out, report)
            print("DigiKey: " + ", ".join(f"{s}={n}" for s, n in report["coverage"].items()))
            print(f"Report: {out / 'digikey.md'}")
            return 1 if report["coverage"]["fail"] else 2 if report["coverage"]["needs_review"] else 0
        circuit = read_json(args.circuit)
        hashes = circuit.get("project_inputs", {})
        if not args.snapshot:
            if not hashes:
                raise ValueError("No live source hashes. Use --snapshot to explicitly review an offline snapshot")
            for path, sha in hashes.items():
                if not Path(path).is_file() or digest(path) != sha:
                    raise ValueError(f"Project input changed or is unavailable: {path}. Extract again or explicitly use --snapshot")
        # Relative source.path values resolve against the folder of the file that
        # contains them, unless --docs-root names one shared document folder.
        docs_root = Path(args.docs_root).resolve() if args.docs_root else None
        if docs_root is not None and not docs_root.is_dir():
            raise ValueError(f"--docs-root is not a directory: {docs_root}")
        rules_base = docs_root or Path(args.rules).resolve().parent
        evidence_base = docs_root or Path(args.evidence).resolve().parent
        report = review(circuit, read_json(args.rules), read_json(args.evidence), rules_base, evidence_base)
        report["source_base"] = {"rules": str(rules_base), "evidence": str(evidence_base)}
        report["snapshot_review"] = args.snapshot
        report["input_hashes"] = {str(Path(p).resolve()): digest(p) for p in (args.circuit, args.rules, args.evidence)}
        if args.snapshot:
            report["scope"] += " Offline snapshot review; current project was not verified."
        if args.digikey_cache:
            report["digikey"] = digikey.digikey_audit(circuit, Path(args.digikey_cache))
        out = new_output(args.output)
        write_json(out / "report.json", report)
        text = markdown(report)
        if report.get("digikey"):
            text += "\n" + digikey.digikey_markdown(report["digikey"], heading=2)
        (out / "report.md").write_text(text, encoding="utf-8")
        print("Coverage: " + ", ".join(f"{s}={n}" for s, n in report["coverage"].items()))
        print("Component identification: " + ", ".join(f"{s}={n}" for s, n in report["identification"]["coverage"].items()))
        print("Component description: " + ", ".join(f"{s}={n}" for s, n in report["description"]["coverage"].items()))
        if report.get("digikey"):
            print("DigiKey: " + ", ".join(f"{s}={n}" for s, n in report["digikey"]["coverage"].items()))
        write_owner_actions(report["identification"], report["description"], out, report.get("digikey"))
        approvals = report["approval_summary"]
        print(f"Passes approved by a human: {approvals['pass_human_approved']}; agent review only: {approvals['pass_agent_only']}")
        print(f"Report: {out / 'report.md'}")
        dk = (report.get("digikey") or {}).get("coverage", {})
        if report["coverage"]["fail"] or report["description"]["coverage"]["fail"] or dk.get("fail"):
            return 1
        if (not report["results"] or report["coverage"]["needs_review"] or report["coverage"]["not_checked"]
                or report["identification"]["coverage"]["needs_review"] or report["description"]["coverage"]["needs_review"]
                or dk.get("needs_review")):
            return 2
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
