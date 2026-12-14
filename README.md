# KiCad Schematic Checker

Checks a saved KiCad design for incomplete or contradictory part data and for violations of datasheet requirements, then tells the design owner exactly which fields to fill or fix. The engine is plain Python with deterministic results: the same design, rules and evidence always give the same report, whichever AI assistant you use with it (Claude, ChatGPT/Codex, a local Ollama model) or none at all.

**New here? Start at [USER_GUIDE.md](USER_GUIDE.md): pick your task, then follow its short guide in [docs/](docs/).**

For development priorities, milestones, and acceptance criteria, see the [project plan](docs/project-plan.md).

- Needs **Python 3.10+** and **KiCad 10** (`kicad-cli`; 8 and 9 work for the schematic, older versions are refused: no command-line ERC). No Python packages.
- Optional: **`pdftotext`** (`sudo apt install poppler-utils`) for datasheet text search, and your own **DigiKey API keys** for catalog checks.
- Never edits your design during a check. The two commands that can (`fill-manufacturer`, `set-fields`) are opt-in and preview first.

## What it checks

| Check | Runs | What it looks at |
| --- | --- | --- |
| **Identification** | every extract | Manufacturer + exact MPN present and consistent; the Value names the same part as the MPN |
| **Description** | every extract | Description filled; for R/C/L the value, package and ratings agree with Value, footprint and rating fields |
| **DigiKey** | `digikey-fetch` + `digikey-check` | MPN exists, manufacturer, lifecycle (Active/Obsolete…), R/C/L value, voltage, tolerance, power, dielectric, package size |
| **Datasheets** | `datasheet-fetch` | finds each part's PDF: your `Docs/` folder first, then the cache, then download |
| **Rules** | `review` | your datasheet requirements: pin connections, component properties, symbol pin count |

Results are `pass`, `fail` (two declared facts contradict each other), `needs_review` (something is missing or can't be read), `not_checked` or `not_applicable`. Anything the tool can't read is never turned into a pass or a fail.

## Quick start

```sh
git clone <this repo> && cd kicad-schematic-checker
python3 -m unittest discover -s tests            # all OK

# 1. read the design (saved project only)
python3 -m kicad_checker extract ~/projects/board/board.kicad_pro --output runs/board-001
# 2. open runs/board-001/owner-actions.md: the list of fields to fill or fix in KiCad
```

With DigiKey keys (see [Credentials](#credentials-and-caches)):

```sh
python3 -m kicad_checker digikey-fetch runs/board-001/circuit.json                         # online, cached
python3 -m kicad_checker digikey-check runs/board-001/circuit.json --output runs/board-001-dk
python3 -m kicad_checker fill-manufacturer ~/projects/board --report runs/board-001-dk           # preview
python3 -m kicad_checker fill-manufacturer ~/projects/board --report runs/board-001-dk --apply   # fill empty Manufacturer fields
python3 -m kicad_checker datasheet-fetch runs/board-001/circuit.json --output runs/board-001-ds
```

After changing the design in KiCad, save and extract again into a new run folder.

## Commands

Component sourcing is now available across DigiKey's catalog: search ICs, MOSFETs,
connectors, sensors, RLC and other items, screen explicit catalog requirements,
report three distinct stocked candidates, check exact-part stock
across DigiKey/LCSC/JLCPCB, or audit the extracted BOM's stock. Start with
[SOURCING.md](SOURCING.md) for examples and limits; [SOURCING_HANDOFF.md](SOURCING_HANDOFF.md)
records implementation status and next steps for another AI assistant.

```sh
python3 -m kicad_checker parts-search examples/sourcing/resistor.json --dry-run
python3 -m kicad_checker parts-search examples/sourcing/catalog.json --dry-run
python3 -m kicad_checker parts-bom runs/board-001/circuit.json --output runs/board-stock-001
python3 -m kicad_checker inventory-check ~/projects/board/board.kicad_pro --stock JLC=stock/jlc.csv --output runs/board-inv-001
```

| Command | Network | Purpose |
| --- | --- | --- |
| `generate-part SPEC.json --output DIR [--library NAME] [--model-var VAR] [--preview]` | no | Symbol, IPC-7351B/7352/7251 footprint (chip, molded, gull-wing, SOT-223/DPAK tab, QFN/DFN, BGA, through-hole) and simplified STEP model from datasheet package dimensions, or from a transcribed manufacturer land. See [guide](docs/15-generate-part.md). |
| `import-pinout PINFILE --output SPEC.json [--package F256] [--into SPEC]` | no | Spec pins and symbol units (per bank, config, power) from a Xilinx, Intel or Lattice pin table file; BGA grid and missing balls derived. See [guide](docs/15-generate-part.md#fpga-and-large-pin-tables-import-pinout). |
| `run PROJECT [--checks …] [--offline] [-y]` | optional | All checks (schematic, DigiKey, fab rules + DRC, refplane, MCU pins vs CubeMX, datasheets) into `<project>_report_R<n>/` next to the `.kicad_pro`, with `summary.md` and full `run.log`. See [docs/13](docs/13-run-all.md) |
| `extract PROJECT --output DIR` | no | Netlist, pins, fields and ERC via `kicad-cli`; identification and description audits |
| `import-netlist NETLIST.xml --output DIR` | no | Same audits from an exported netlist (no ERC, no freshness check) |
| `digikey-fetch CIRCUIT [--refresh] [--max-age DAYS]` | yes | Look up every unique MPN and cache it; answers older than 30 days and failed lookups are asked again |
| `digikey-check CIRCUIT --output DIR` | no | Compare cached DigiKey data with the schematic |
| `parts-search REQUEST.json --output DIR [--online] [--replace MPN]` | optional | Search any catalog category; screen supplied requirements and count distinct stocked candidates |
| `parts-stock MPN --manufacturer NAME --output DIR [--online]` | optional | Exact-part stock and lifecycle, suppliers kept separate |
| `parts-bom CIRCUIT --output DIR [--boards N] [--online]` | optional | Stock audit grouped by manufacturer/MPN; demand from populated reference count |
| `inventory-check DESIGN --stock FILE --output DIR [--boards N] [--alternatives-for R27,C2]` | optional | Compare the BOM with your stock CSV/XLSX (e.g. JLCPCB inventory); asks boards, market check, and which lines get R/C/L alternatives |
| `parts-list LIST --output DIR [--online] [--boards N] [--stock FILE] [--against DESIGN] [--dry-run]` | optional | Check a recommended parts list or vendor reference BOM on DigiKey (lifecycle, stock, vendor alternates, R/C/L alternatives); `--against` compares your schematic with it; `--dry-run` shows the column mapping only. See [docs/12](docs/12-parts-list.md) |
| `mcu-pins CIRCUIT --ioc FILE --output DIR [--ref U1]` | no | STM32CubeMX pin configuration vs the MCU's schematic nets. See [docs/14](docs/14-mcu-pins.md) |
| `datasheet-fetch CIRCUIT --output DIR [--docs DIR] [--offline] [--all]` | optional | Locate a datasheet PDF per active part (`--all` adds R/C/L) |
| `review CIRCUIT --rules R --evidence E --output DIR` | no | Evaluate rules; options `--snapshot`, `--docs-root`, `--digikey-cache cache/digikey` |
| `fill-manufacturer PROJECT [--report R] [--prefer NAME] [--apply]` | no | Fill **empty** Manufacturer fields from DigiKey (newest `<project>_report_R<n>` by default; `tools/fill_fields.py` is the same tool) |
| `set-fields PROJECT REF.FIELD=VALUE … [--csv FILE] [--apply]` | no | Write your own values by reference (`IC2.MPN=…`); MPN/Manufacturer mean every field of that role. See [docs/16](docs/16-set-fields-and-compare.md) |
| `compare OLD_REPORT NEW_REPORT [--output FILE]` | no | What changed between two runs: connections joined/split, parts and fields, ERC and step counts. See [docs/16](docs/16-set-fields-and-compare.md) |

**PCB manufacturability (any fab; JLCPCB profile included):** `python3 -m fab_rules install BOARD.kicad_pro`
writes KiCad 10 custom DRC rules for the board's stackup from a fab profile, an optional IPC design
class and your house rules (strictest value wins); `python3 -m fab_rules preflight BOARD.kicad_pro`
checks what DRC can't (size, thickness, finish, paid options). See [guide 8](docs/08-fab-rules.md).

**PCB return paths:** `python3 -m refplane check BOARD.kicad_pro` checks that the routed nets of
the net classes you pick run over unbroken GND (or, with a warning, PWR) copper on the adjacent
layer: antipads, cutouts, split crossings, plane edges, stale fills. See
[refplane/README.md](refplane/README.md).

## Outputs

Each single command writes into its own new folder under `runs/` (git-ignored). `run` writes
`<project>_report_R<n>/` next to the project instead ([docs/13](docs/13-run-all.md)):

| File | Content |
| --- | --- |
| `nets.md` | Split nets (local and global label with one name: open connections) and named single-pin nets |
| `owner-actions.md` | **Start here.** What the owner must fill or correct, parts with the same actions grouped |
| `erc.md` | KiCad ERC grouped by what to change: circuit, power flag, symbol pin type, names, library |
| `identification.md` | Manufacturer/MPN audit with a grouped "What to fix" summary |
| `description.md` | Description audit and cross-checks |
| `digikey.md` | DigiKey comparison per component |
| `datasheets.md` | Which PDF was used for each MPN, and where it came from |
| `report.md` | Rule results from `review` |
| `circuit.json`, `netlist.xml`, `erc.json` | Raw extraction data |

## Exit codes

`0` everything complete and passing · `1` a `fail` (a contradiction) · `2` something to review or fill · `3` invalid input or tool error. `extract` returns 0 when extraction itself worked. Code 0 means "no open items in what was checked", not a full design approval.

## Credentials and caches

- **Keys:** `cp .env.example .env` and fill in **your own** DigiKey app keys (developer.digikey.com → Production App → *Product Information V4*). `.env` is git-ignored; `.env.example` stays empty. Environment variables override it (use them in CI). Don't share keys: they are personal and the daily quota is per app.
- **Caches:** everything downloaded stays in `cache/` in this folder (git-ignored): `cache/digikey/` (one JSON per MPN) and `cache/datasheets/` (PDFs stored by hash, plus extracted text). Each MPN is fetched once and reused by every project.

## Folder layout

```text
kicad_checker/   the engine (CLI, parsers, audits, DigiKey, datasheets)
tools/           opt-in helpers: fill_fields.py, digikey_capture.py
fab_rules/       fab profile + design class + house rules -> KiCad 10 PCB design rules (.kicad_dru) + preflight
jlcpcb_rules/    old name of fab_rules (kept so old commands work)
refplane/        reference-plane continuity check (traces over antipads, splits, plane edges)
tests/           unit tests (offline; real DigiKey responses as fixtures)
examples/        synthetic demo netlists, rules and evidence
rules/           reusable rule packs (drafts until reviewed)
runs/, cache/    your outputs and downloads (git-ignored)
```

## How the checks work

### Identification

Every populated, purchasable part needs a **Manufacturer** and an exact **MPN**. Accepted field names include `Manufacturer`, `Manufacturer_Name`, `Mfr`, `MFG` and `MPN`, `Manufacturer_Part_Number`, `Mfr. Part #`, `PRT.NUM` (case, spaces and punctuation ignored). Empty values and placeholders (`TBD`, `?`, `N/A`) don't count, aliases that disagree are conflicts, and an LCSC/JLCPCB code alone is not an MPN.

For non-R/C/L parts the **Value** is compared with the MPN: equal, or a family prefix (`LP5912` for `LP591233MDRVREP`), passes. A different variant (`…-SP` vs `…-TU`, often only packaging), an unrelated part number, or an MPN shorter than the Value (probably only a family name) is `needs_review`. Generic library values (`Conn_01x06`, `MountingHole_Pad`) are not compared.

Exempt: DNP parts, KiCad power symbols, and parts with `Checker_NonPurchasable = true` **plus** a `Checker_ExemptionReason`. Mounting holes, connectors and test points are not exempt automatically.

### Description

Every part needs a `Description`. For R/C/L (references `R1`, `C2`, `L3`…) it must state the **value** and, when the footprint has a size code, the **package**. It is then compared with the Value, the footprint size (`C_0805_2012Metric` → 0805), the part type, and any `Voltage`/`Tolerance`/`Power`/`Dielectric` fields. Distributor text works as-is: `2.2 µF ±10% 25V Ceramic Capacitor X7R 0805 (2012 Metric)` or `CAP CER 2.2UF 25V X7R 0805`. Generic text like `Unpolarized capacitor` stays `needs_review`.

### DigiKey

Exact-MPN keyword search (API v4). A contradiction in value, category, ratings or package size is a `fail`. Not found, ambiguous listings, a different manufacturer name, or a non-Active lifecycle are `needs_review`. An empty Manufacturer gets a suggestion that `fill_fields.py` can apply. IC packages and pin counts from package names are reported only, because names like `TO-39-3` can be wrong. DigiKey data is distributor catalog data, not manufacturer evidence.

### Datasheets

Search order per MPN: PDFs in the project's `Docs/`, `docs/`, `datasheets/`… (subfolders included, hidden folders like `.history` skipped). A file matches when its name contains the MPN, its name equals DigiKey's datasheet file name, or its text lists the MPN; a PDF that names 3 or more of the design's MPNs (reference schematic, BOM, specification) is not matched by its text. `run` copies every PDF it got from the cache or a download into `<project>/datasheets/<MPN>.pdf` and lists the missing ones in `<project>/datasheets/missed/MISSED.md` (drop PDFs there; `--no-project-datasheets` turns this off). Then the cache, then a download from DigiKey's link (https first, TI's redirect pages turned into the direct `/lit/ds/symlink/<part>.pdf`, 60 s limit, real PDFs only). Two matching local files → `needs_review`. A failed download tells you the URL to fetch by hand.

### fill-manufacturer

Fills only **empty** Manufacturer fields (the symbol's MPN must still match the DigiKey lookup; several names resolved by `kicad_checker/manufacturer_aliases.json` or `--prefer`), reusing an existing empty field such as `Manufacturer_Name`. It edits only the active design (root sheet and its sub-sheets, never `.history`), refuses while KiCad has the file open, and previews unless `--apply` is given. Check the result with `git diff` in your design repo.

### Rules and evidence (`review`)

Requirements from datasheets are written as JSON rules (`connected`, `component_property`, `symbol_pin_count`, `manual`, `heuristic`) with sources (relative `source.path` + `sha256`; a changed file makes the check `needs_review`). Facts come from the saved schematic (`schematic_field`, e.g. `Value`) or from the exact part's specification. Units are converted exactly (`10 uF` = `10000 nF`), and dielectric codes are normalized (`NP0` = `C0G`). Rules stay `draft` until reviewed. Reports count passes as human-approved only when a person added `approved_by_human`; agents never write that field. Details: [SYMBOL_CHECKS.md](SYMBOL_CHECKS.md) for pin counts, [SCHEMATIC_SHEET_INPUT.md](SCHEMATIC_SHEET_INPUT.md) for describing each sheet's intent, `examples/` for runnable inputs.

## Limits

No simulation, PCB layout, footprint pad-mapping or pin-name checks, and no automatic rule generation from datasheets (yet). Nets are not merged across zero-ohm resistors. Named assembly variants are not supported (default assembly only). The freshness check covers the root schematic, its sub-sheets and the `.kicad_pro`, not external libraries.

## For AI assistants

Start with [AGENT_GUIDE.md](AGENT_GUIDE.md): the review workflow, the component source policy (DigiKey for passives, manufacturer documents for active parts), and what an agent must never do (edit the design, approve its own rules, invent evidence).
