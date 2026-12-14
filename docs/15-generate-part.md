# 15. Generate a library part: symbol, IPC-7351B / IPC-7251 footprint, 3D model

Give your assistant the exact orderable MPN and the datasheet (a local PDF is enough). It reads the
pin table and package drawing into a JSON spec. The tool then does the arithmetic and writes the
KiCad files. The assistant transcribes and you review. The calculation is deterministic.

[← All guides](../USER_GUIDE.md)

## What you get

```
<output>/
  <library>.kicad_sym                  symbol (omitted when the spec has no pins, e.g. a resistor)
  <library>.pretty/<footprint>.kicad_mod
  <library>.3dshapes/<footprint>.step  simplified box model, KiCad 3D convention
  review.md                            the IPC calculation, warnings and a release checklist
  source-spec.json                     the spec exactly as used
```

- **Footprint**: IPC-7351B land pattern at density L, N or M, with rounded-rectangle pads (25 %,
  max 0.25 mm) and a courtyard sized to IPC excess on a 0.01 mm grid. Fab outline has a pin-1 bevel.
  Silkscreen is kept 0.2 mm from copper and has a pin-1 triangle. Exposed pads get split paste
  windows at the coverage you ask for (default 60 %). The footprint name is the IPC-7351 name
  (`SOIC127P600X175-8N`) unless you set `footprint_name`.
- **3D model**: a STEP AP214 file: body, one solid per lead (gull-wing leads are a single bent
  profile), exposed pad or tab, through-hole leads below the board, and a pin-1 mark. It is accurate
  for fit and height checks and MCAD export, but it is not a vendor model. The file header carries a
  fixed date (2000-01-01, or `SOURCE_DATE_EPOCH` if set), so regenerating an unchanged part gives a
  byte-identical file and no git diff.
- **Symbol**: one rectangle per unit (give pins a `unit` number to split an FPGA or MCU by bank or
  function). Pins go on left, right, top or bottom in the order you list them, all on the 100 mil grid.
  Footprint, Datasheet, Description, Manufacturer and MPN fields are filled.

Supported packages:

| `family` | Packages | IPC-7351B goals |
| --- | --- | --- |
| `chip` | 2-terminal chip R, C, L, ferrite, fuse, chip LED/diode | chip table, <1608 or >=1608 metric |
| `molded` | SMA/SMB/SMC, SOD-123F, tantalum, molded inductors (inward L-bend leads) | molded body |
| `gullwing` | SOIC, SOP/SSOP/TSSOP/MSOP, SOT-23/SC-70, QFP (2 or 4 sides), optional exposed pad | gull-wing, pitch >0.625 or <=0.625 |
| `gullwing` + `tab` | SOT-223 (`style: gullwing`), DPAK/D2PAK/TO-252/TO-263 (`style: flat_lug`) | gull-wing; flat lug: toe goal, heel 0 |
| `no_lead` | QFN, DFN/SON (2 or 4 sides), optional exposed pad | flat no-lead (toe fillet) |
| `bga` | BGA, FBGA, CSP ball arrays on a full grid with depopulated balls | IPC-7352 ball land, NSMD |
| `tht` | DIP, pin headers and sockets, axial and radial parts, any pin grid with round or rectangular leads | IPC-2222 / IPC-7251 hole and land |

**Not supported:** staggered or mixed-pitch BGAs, solder-mask-defined BGA lands, J-lead (PLCC/SOJ),
pull-back QFN, castellated modules, oval or slotted THT pads, press-fit pins, mounting pegs and other
non-electrical holes, staggered THT rows, multiple pads per pin and thermal vias. The tool rejects
specs it cannot represent. Use the manufacturer-land mode below or draw those parts by hand.

## IPC or the manufacturer's land?

IPC-7351B computes the land from the **package** tolerances. With the same inputs, the results
equal KiCad's official libraries: the unit tests feed in the dimensions KiCad's footprint generator
uses and check SOIC-8, TSSOP-20, LQFP-48, QFN-20, SOT-23-5, 0402, 0603, 0805 and FCPBGA-780. With
the min/max tolerances from your datasheet the lands can differ from KiCad's by a few tenths of a
millimetre. That is expected: wider tolerances give larger lands. For example, the SOT-23-5 example
(span 2.6 to 3.0 mm) gives 1.4 x 0.6 mm pads where KiCad's library, built from a nominal 2.8 mm
span, has 1.325 x 0.6 mm. KiCad's SOT-223, DPAK and through-hole footprints are hand-specified, not
IPC-calculated, so they are not a reference for those families.

Use the manufacturer's **recommended land pattern** instead when the datasheet gives one for a QFN
or DFN thermal pad, for power packages, for fine-pitch parts under 0.5 mm, or for any part whose land
is part of its qualification (RF, sensors, crystals). Use the IPC calculation as a cross-check.

## Agent workflow

1. **Identify the package.** Match the MPN's package suffix to the drawing, for example `DBV` →
   SOT-23-5. Record document number, revision and page or figure in `land_source` and `pin_source`.
   If the drawing that applies is ambiguous, stop and ask.
2. **Transcribe dimensions as min/max** from the drawing's table. Give each value as `[min, max]`
   or `[min, nom, max]` in mm, or as a single number when only a basic dimension (BSC) is given.
   Convert inches only from the drawing's own inch column. Use **maximum** height (A).
   | Spec field | JEDEC letter | Meaning |
   | --- | --- | --- |
   | `body_x_mm`, `body_y_mm` | E1, D (gull-wing); E, D (no-lead); L, W (chip) | Plastic body. X is across the rows, Y along pin 1's row |
   | `lead_span_x_mm` | E | Gull-wing tip to tip across the left/right rows |
   | `lead_span_y_mm` | D (QFP) | Tip to tip across top/bottom rows (4-sided gull-wing only) |
   | `terminal_length_mm` | L (or T) | Foot/terminal length that solders |
   | `terminal_width_mm` | b | Lead width (not needed for `chip`) |
   | `pitch_mm` | e | Pin pitch |
   | `height_mm` | A | Overall height, max is used |
3. **Orientation.** The board top view has X to the right and Y down. Pin 1 sits at top-left, pins
   number counter-clockwise, and the left/right rows run along Y. `pins_left_right` counts the
   terminal positions on each left and right side. `pins_top_bottom` counts each top and bottom side.
   For a missing lead, list its position in `omit_positions` (SOT-23-5: `[5]`, SOT-23: `[2, 4, 6]`).
   Pad numbers then continue in sequence. Set `keep_position_numbers: true` when the datasheet keeps
   the gap in the numbering.
4. **Exposed pad.** Use the manufacturer's recommended thermal land for `size_mm`, or the EP's
   nominal D2 x E2 if there is none. Use the datasheet's pin number for the pad (`21`, `EP`).
   The tool keeps 0.2 mm copper clearance between pads and the EP by moving the inner pad edges out,
   and notes the move in review.md.
5. **Tab packages.** Add a `tab` object to a `gullwing` spec. Leads are on the left only
   (`pins_left_right` counts them, `pins_top_bottom` must be 0); the tab is on the right and has the
   number you give it (SOT-223 is usually `4`; KiCad's `TabPin2` variant uses `2`, the tool notes
   the shared number).
   - **SOT-223** (`"style": "gullwing"`, plus `number`, `width_mm` = b1): the tab is a wide gull-wing
     lead with the same span and foot as the other leads.
   - **DPAK/D2PAK** (`"style": "flat_lug"`, plus `number`, `width_mm` = E1/b3 tab width, `length_mm` =
     D1/L4 length of the soldered tab underside from its outer edge, `projection_mm` = L3 how far the tab
     sticks out of the body). `lead_span_x_mm` is the overall length H (lead tips to tab tip) and the
     origin is its centre. The tab land gets the gull-wing toe goal at its outer edge and no heel goal,
     because its inner end is under the body; paste is four windows covering 70 %. Review.md always
     warns you to compare the tab land with the manufacturer's recommended land.
   - Cut centre leads: `omit_positions: [2]` with `keep_position_numbers: true`.
6. **Through-hole** (`"family": "tht"`). Pins sit on a grid of `columns` (X, `pitch_mm`) by `rows`
   (Y, `pitch_y_mm`, default `pitch_mm`). `numbering` is `row_major` (headers: 1 2 / 3 4 ...,
   default), `column_major` or `counter_clockwise` (DIP; needs `columns: 2`). Give the lead as
   `lead_diameter_mm` (round) or `lead_width_mm` + `lead_thickness_mm` (rectangular; the diagonal is
   used). Holes and lands follow IPC-2222 / IPC-7251, level C/B/A for density L/N/M:
   - finished hole = maximum lead size + 0.15 / 0.20 / 0.25 mm, rounded up to 0.05 mm;
   - land = hole + 2 x 0.05 mm annular ring + fabrication allowance 0.4 / 0.5 / 0.6 mm, rounded up to 0.05 mm;
   - when the land does not leave 0.25 mm copper to the next land, it is reduced and review.md notes
     it; an annular ring below 0.15 mm is a warning. Override with `hole_diameter_mm` and
     `pad_diameter_mm` (for example the connector maker's recommended hole).
   The origin is pin 1 and pin 1 has a square land, as in KiCad's libraries. `body_offset_mm` [dx, dy]
   moves the body from the pin-array centre (connectors whose housing is not centred on the pins).
   `standoff_mm` is the body's height above the board, `lead_length_below_mm` (default 3) is for the 3D
   model.
7. **BGA.** Give `columns`, `rows`, `pitch_mm`, the ball diameter as min/nom/max and `standoff_mm`
   (A1). Ball A1 is top-left in the board top view. Package drawings are usually **bottom views**,
   with A1 shown top-right: keep the ball names as printed and do not mirror them, because the tool
   places the grid itself. Rows skip I, O, Q, S, X and Z (JEDEC), and after Y come AA, AB and so on.
   List missing balls in `omit_balls` as names or rectangles (`["A1", "D4:E5"]`). Land diameter is the
   IPC-7352 ratio of the nominal ball (collapsible: -25/-20/-15 % for L/N/M). When the manufacturer
   specifies the land, which is common for FPGAs (for example Xilinx UG1099, 0.4 mm NSMD for 0.8 mm
   pitch), set `pad_diameter_mm`. For more than about 40 balls, split the symbol into units (power, banks,
   configuration) with each pin's `unit`.
8. **Pins.** Transcribe the pin table separately from the land drawing. Include NC and the EP pin.
   Choose electrical types from the documented function: `power_in` for supplies and ground, and
   `no_connect` only for pins documented as no-connect. The tool fails when pin numbers and pad
   numbers differ. Omit `pins` for passives and use KiCad's `Device:R/C/L` symbols instead.
9. **Generate and look.** Run the command with a new output folder and `--preview`, then open the
   SVGs. Compare pad 1, the numbering direction, the row span and the EP against the drawing again.
10. **Report** to the engineer: the source references, review.md's warnings and notes, and every
   assumption (for example "EP land from figure 12, not the package drawing").

## Spec examples

Ready-made: [SOIC-8](../examples/library/ipc-soic8.json), [QFN-20 with EP](../examples/library/ipc-qfn20.json),
[SOT-23-5](../examples/library/ipc-sot23-5.json), [0603 resistor](../examples/library/ipc-r0603.json),
[SMA diode](../examples/library/ipc-sma-diode.json), [BGA-60, two symbol units](../examples/library/ipc-bga60.json),
[SOT-223](../examples/library/ipc-sot223.json), [DPAK](../examples/library/ipc-dpak.json),
[DIP-8](../examples/library/ipc-dip8.json), [2 x 5 pin header](../examples/library/ipc-header2x5.json),
[axial resistor](../examples/library/ipc-axial-r.json). All parts are fictional and use JEDEC-style
dimensions.

```json
{
  "id": "DemoLdo", "manufacturer": "Fictional", "mpn": "DEMO-LDO-33", "reference": "U",
  "package": "SOT-23-5, P0.95 mm", "datasheet": "https://...", "description": "3.3 V LDO",
  "pin_source": "Datasheet SBVS123B, table 5-1", "land_source": "IPC-7351B from DBV package drawing, page 30",
  "view": "board_top",
  "pins": [{"number": "1", "name": "IN", "type": "power_in", "side": "left"}, "..."],
  "ipc": {
    "family": "gullwing", "density": "N", "pitch_mm": 0.95, "pins_left_right": 3, "omit_positions": [5],
    "body_x_mm": [1.5, 1.7], "body_y_mm": [2.8, 3.0], "height_mm": [0.9, 1.45],
    "lead_span_x_mm": [2.6, 3.0], "terminal_length_mm": [0.3, 0.6], "terminal_width_mm": [0.3, 0.5]
  }
}
```

THT `ipc` object: required `family: "tht"`, `pitch_mm`, `columns`, `rows`, `body_x_mm`, `body_y_mm`,
`height_mm`, and `lead_diameter_mm` or `lead_width_mm` + `lead_thickness_mm`. Optional `density`,
`pitch_y_mm`, `numbering`, `omit_positions`, `keep_position_numbers`, `body_offset_mm`, `standoff_mm`,
`lead_length_below_mm`, `hole_diameter_mm`, `pad_diameter_mm`, `ipc_prefix`.

BGA `ipc` object: required `family: "bga"`, `pitch_mm`, `columns`, `rows`, `body_x_mm`, `body_y_mm`,
`height_mm`, `ball_diameter_mm`. Optional `density`, `pitch_y_mm`, `ball_type` (`collapsible`
default, or `non_collapsible`), `pad_diameter_mm`, `omit_balls`, `standoff_mm`, `ipc_prefix`.

Optional keys:
- **Top level:** `datasheet`, `description`, `footprint_name`, `stack_power_pins` (true: power inputs with
  the same name on one side of a unit share one place, the first visible and the rest hidden passive,
  as KiCad's library convention asks).
- **In each pin:** `unit` (1, 2, ...; no gaps).
- **In `ipc`:** `density` (default N), `pins_top_bottom`, `omit_positions`, `keep_position_numbers`,
  `exposed_pad` {`number`, `size_mm`, `paste_coverage`, `paste_grid`}, `ipc_prefix` (name prefix such as
  `CAPMP`), `polarized` (chip/molded: pin-1 marks and cathode band), `standoff_mm` and
  `lead_thickness_mm` (3D only).

Density: **N** for most boards, **L** for dense layouts with a capable assembler, **M** for hand
soldering, wave soldering or high reliability.

## FPGA and large pin tables: import-pinout

Typing 300+ balls by hand is where symbol errors come from. `import-pinout` reads the vendor's
machine-readable pin table and writes the `pins` of a spec, grouped into symbol units:

| Vendor file | Where to get it | `--package` |
| --- | --- | --- |
| AMD/Xilinx package file, `<device><package>pkg.txt` (7-series, Spartan-6, UltraScale, UltraScale+) | AMD "Package Pinout Files" page for the family | not needed (one package per file) |
| Intel/Altera pin-out file, `.txt` (Cyclone, MAX 10, Arria, Stratix) | Intel "Pin-Out Files" page for the device | required when the file lists several packages, e.g. `F256`, `E144` |
| Lattice pinout `.csv` (ECP5, CrossLink, MachXO, iCE40...) | Lattice product page, Pinout file | required when several packages, e.g. `CABGA381` |

```sh
python3 -m kicad_checker import-pinout xc7a35tcsg324pkg.txt --id XC7A35T-CSG324 --output runs/a35/spec.json
python3 -m kicad_checker import-pinout ECP5U25Pinout.csv --package CABGA381 --output runs/ecp5/spec.json
python3 -m kicad_checker import-pinout 10m08sa.txt --package E144 --into my-qfp-spec.json --output runs/m08/spec.json
```

What it writes:
- **Pins:** every bonded ball of that package, number as in the file, name as in the file. Intel and
  Lattice optional, configuration and dual functions are appended (`IO/DIFFIO_L6n/DATA0`), and repeated
  plain `IO` names get the ball appended (`IO_D4`). Package cells that are empty or `-` are unbonded
  and skipped; Xilinx `No-Connect = NC` balls become `no_connect`.
- **Units:** one per I/O bank (bank supply pins such as `VCCO_14` on top), one for pins without a bank
  (configuration, JTAG), one Power unit (supplies left; ground, NC and reserved right). Units above 80
  visible pins are split; change it with `--max-unit-pins`. `stack_power_pins` is on, so 40 GND balls
  show as one pin.
- **BGA grid:** for JEDEC ball names, `columns`, `rows` and missing balls as `omit_balls` rectangles.
  Pitch, body, height, ball diameter and standoff are `TODO` until you fill them from the package
  drawing; generate-part refuses the spec until then. For QFP/QFN, `ipc.family` is `TODO`.
- `--into SPEC` keeps an existing spec (package dimensions, MPN, sources) and replaces only `pins` and
  `pin_source`; for a BGA it adds `columns`, `rows` and `omit_balls` only where missing.

Review before you use the symbol:
- **Electrical types are guessed from names** (`IO*` bidirectional, `GND/VCC*` power input, TDO
  output, TCK/TMS/TDI/PROGRAM_B/nCONFIG input, MGT RX/TX input/output, everything else passive).
  Open-drain and analog pins (DONE, INIT_B, VP/VN, DXP) stay passive.
- The exposed pad of an EQFP/QFN is usually not in the vendor table. Add it as a pin (e.g. `GND`,
  number `145`) and as `exposed_pad.number`.
- Vendor files change between revisions: record the file name and date. The importer stores the
  file name in `pin_source`.
- The unit split is a starting point. Rearrange `side` and `unit` in the spec for your schematic
  (for example DDR byte lanes together) and re-run generate-part.

## Run

```sh
python3 -m kicad_checker generate-part examples/library/ipc-soic8.json --output runs/opamp --preview
python3 -m kicad_checker generate-part my-part.json --output runs/my-part --library MyProject
```

- `--library NAME`: names the `.pretty`, `.kicad_sym` and `.3dshapes` outputs and the symbol's Footprint field
  (`NAME:footprint`). Use your project library's nickname, then copy the footprint and STEP into its
  folders. The symbol has to be copied into your `.kicad_sym` with KiCad's symbol editor.
- `--model-var VAR`: for a **shared library**. The footprint's model path becomes
  `${VAR}/<library>.3dshapes/<footprint>.step`. Define `VAR` once on each computer in KiCad's
  Preferences > Configure Paths (for example `ATIC_3DMODELS` pointing at the library repository) and
  copy the `.3dshapes` folder there.
- `--model-dir PATH`: any other model folder, written as given. An absolute path (`/home/...`,
  `C:\...`) works only on your computer, so review.md warns about it.
- Default (neither option): `${KIPRJMOD}/<library>.3dshapes`, right for a library that lives in the
  project folder; review.md notes it.
- `--preview`: checks both files with `kicad-cli` (exit code 1 if KiCad cannot read them) and writes
  SVG previews to `<output>/preview`. Point `KICAD_CLI` at kicad-cli if it is not on PATH.

## Manufacturer land mode

When the datasheet gives a recommended land pattern, transcribe it pad by pad instead of the `ipc`
object. See [the synthetic example](../examples/library/demo.json):

- Required fields: `body_mm` [x, y], `pads` [{`number`, `center_mm`, `size_mm`}], `pins` and `pin_source`.
- `height_mm` is optional and adds a body-only STEP model.
- Pad centres are in the board top view (convert bottom-view drawings), with the body centre as origin.
- Pads are rectangular SMD with KiCad's default mask and paste. Holes, slots, custom paste, rotated
  lands and keepouts are not supported.

## What the tool checks and what it does not

It rejects:
- touching or overlapping copper, corner pads of 4-sided packages included;
- pin/pad number mismatches;
- impossible dimensions (min above max, two terminals longer than the body);
- unknown fields, which usually means a typo.

It warns about copper gaps below 0.15 mm.

It does **not** check your fabricator's limits, DFM or thermal design. A successful `--preview`
shows only that KiCad can read the files. The source citations are recorded as given, and the
engineer has to review them against the drawing before releasing the part.
