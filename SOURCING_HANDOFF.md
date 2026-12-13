# Handoff: component sourcing for the hardware design assistant

Updated: 2026-10-25 (Asia/Tbilisi).

## User's objective

Grow this KiCad checker into a hardware design assistant. The immediate problem is
BOM churn caused by unavailable/obsolete components. Support discovery across all
DigiKey categories; check stock separately at DigiKey, LCSC
and JLCPCB; find at least three normally stocked alternatives to explicit criteria
or an existing MPN. Keep the system understandable and usable by Claude, Codex,
local models or a person without relying on one AI provider.

For requests to create a missing CAD library part, use the offline [library generation workflow](docs/15-generate-part.md): symbol, IPC-7351B footprint and simplified STEP model from the datasheet's pin table and package drawing (or a transcribed manufacturer land). It requires manufacturer pin and package evidence. `import-pinout` reads Xilinx, Intel and Lattice pin table files into spec pins and bank/config/power units (electrical types are name heuristics and need review); tested against 9 real vendor files, generated parts loaded in KiCad 9.

## Read first

`AGENTS.md` → `README.md` → `SOURCING.md`. The separate schematic-review source
policy is in `AGENT_GUIDE.md`. Tests and examples are executable specifications.
The implementation is Python 3.10+ with **no new package dependencies**.

## Delivered in this iteration

- `parts-search REQUEST.json`: all-category search, built-in RLC/diode profiles, bounded DigiKey keyword
  discovery, exact local catalog screening, supplier stock enrichment, explicit
  target count/shortfall, original-MPN exclusion with `--replace`.
- `parts-stock MPN --manufacturer NAME`: exact identity stock/lifecycle report.
- `parts-bom CIRCUIT.json`: stock audit using existing checker extraction, grouped
  manufacturer/MPN, populated quantity × board count; keeps DNP, unknown identity
  and budget-exhausted rows visible.
- Official API adapters for DigiKey and LCSC, plus JLCPCB exact-C-code detail lookup.
  LCSC C-codes provide JLCPCB lookup leads; returned code and MPN must match.
- Offline caches, dated import/snapshot interchange, safe dry run, per-supplier
  request budgets, partial-failure diagnostics and immutable report directories.
- RLC constraints include nominal value, package, max tolerance, AEC-Q200, capacitor
  dielectric and explicit additional numeric/text parameters. All types can count
  as stocked catalog matches to supplied criteria; every type still requires
  manufacturer-backed engineering review before substitution.
- Arbitrary nonempty `kind` labels, explicit category names/IDs, optional generic
  packages, explicit generic qualification, dimensionless count constraints, signed
  scalar conversions and complete returned catalog descriptions/parameters.
  Generic searches without category are discovery-only and do not count toward
  the screened target. Numeric category filters reach the API and use isolated caches.
- Latest observations win for the same supplier/code; equal-time conflicts stay
  unresolved. Packaging and supplier stocks are never summed.
- `examples/sourcing/`: seven request examples and two honestly dated existing
  DigiKey response. Its date-only stock observation intentionally fails freshness.

## 2026-10-25 fixes (Claude review)

- Distinctness: same manufacturer + identical catalog specification (`spec_signature`) counts
  once (`variant_of`), and variants of an excluded original become `excluded_variant`. Before
  this, three reel/grade suffixes of one TI LDO reported `target_met 3/3`.
- Supply diversity: new `min_manufacturers` (default 2, capped by `min_alternatives`);
  reports add `distinct_manufacturers` and `manufacturer_shortfall`.
- Footprint: new `supplier_device_package`; for non-chip packages, a Supplier Device Package
  with extra outline information is unresolved unless requested. Pin-count/body-size
  differences are mismatches. Before this, a 3x3 part matched a 2x2 request through
  `Package / Case` alone. `examples/sourcing/regulator.json` now states `6-WSON (2x2)`.
- Tests: 155 → 159 (4 new; 2 existing tests updated to use distinct manufacturers and a
  consistent synthetic diode package).
- First live DigiKey run (runs/live-resistor-001): target_met, 33 counted / 10 manufacturers,
  16 variants collapsed. NRC04J103TRF is listed by DigiKey as ±1% but its NIC code suggests ±5%;
  catalog data errors are possible, so engineering review stays mandatory.
- Compact `sourcing.md` by default (366 KB → 22 KB on the live run); `--full-report` keeps the
  old full listing in `sourcing-full.md`. JSON is unchanged. Tests: 160.
- Server-side DigiKey filters, phase A (see SOURCING.md): category name→ID via cached
  `GET /products/v4/search/categories`, MinimumQuantityAvailable, InStock/NormallyStocking,
  ExcludeMarketPlace, sort by QuantityAvailable desc; HTTP 400 → one retry without the
  unverified options + warning. No StatusFilter (status IDs unknown; lifecycle is checked locally).
  `tests/test_search_filters.py` (6 tests, mocked). Tests: 166.
- Live 2026-10-25 (runs/live-resistor-002, live-regulator-001): DigiKey accepted InStock,
  NormallyStocking, ExcludeMarketPlace and the QuantityAvailable sort (no HTTP 400). Resistor
  rejects fell 80 → 47 without the category filter. Category resolution failed because the live
  tree nests under `Children` (product records use `ChildCategories`); fixed, and verified offline
  against the real cached tree: Chip Resistor - Surface Mount = 52, LDO = 699, Fixed Inductors = 71,
  Ceramic Capacitors = 60, Headers, Male Pins = 314. Unknown names now suggest close matches
  (e.g. MOSFET: "Single FETs, MOSFETs" (278)). The category filter itself still needs one live run.
- 2026-10-25 scope (user): realistic substitution focus is R/C/L, diodes and transistors;
  IC/regulator/MCU search stays discovery-only.
- Discretes: `evaluate_numeric` handles test conditions (`at`), ranges (`op: covers`) and
  Ta/Tc suffixes (`qualifier`, else worst case); package matching accepts any comma-separated
  DigiKey name. `examples/sourcing/mosfet.json` (category 278), `diode.json` extended.
  `tests/test_discretes.py` (synthetic strings in DigiKey format). Tests: 173. Not yet live.
- Next, in order: (1) live check of the phase A category filter (resistor-003, regulator-002)
  plus a live MOSFET and diode run; (2) built-in mosfet/bjt/zener/TVS profiles (category
  inference + polarity/type checks); (3) baseline-MPN → draft requirements for RLC and
  discretes; later: phase B parametric value-ID filters, manufacturer aliases before
  LCSC/JLCPCB live tests.

## 2026-10-25: inventory-check (Claude)

User request: compare a KiCad project's parts with company stock (JLCPCB inventory export or
any CSV), ask the number of boards, then optionally check market stock for missing/short
parts and find alternatives (R/C/L first, as before).

- New files: `kicad_checker/sourcing/stockfile.py` (CSV/XLSX reader, header/column detection,
  stdlib-only XLSX), `inventory.py` (pure BOM grouping, matching, spares, R/C/L spec parsing,
  in-stock alternatives, request drafting), `inventory_cli.py` (prompts/flags, market check via
  `parts-stock`, DigiKey alternatives via `parts-search`, reports). `cli.py` registers
  `inventory-check`. `tests/test_inventory.py`: 21 offline tests (synthetic JLC-format CSV,
  synthetic XLSX, mocked supplier runs, simulated prompts). Tests: 173 → 194.
- Real-data check (offline, not committed): user's JLCPCB "All_Parts" sheet (113 rows; columns
  MFR Part #, JLCPCB Part #, Total Qty + three pool columns, Value, Footprint, Description; no
  manufacturer column) against runs/earth-sensor-extract-v06/circuit.json, 5 boards:
  15 lines, 10 in stock, 1 insufficient (MLX90640: 0 in stock), 4 not in stock; ERJ-2RKF6200X
  matched ERJ2RKF6200X; H1–H4 excluded via exclude_from_bom; C2/C37 GCM21BR71E225KA73L found
  CL21B225KAFVPNE in stock as a `possible` alternative (AEC-Q200 not stated). 11 lines have no
  LCSC field but match stock C-codes (reported as `(stock: C…)`).
- Decisions (user): spare = configurable % + minimum (default 5%, ≥2 per line); prompts in a
  terminal with the same answers as flags for AI agents. Total Qty is used by default for the
  JLC sheet (JLCPCB + Global Sourcing + Consigned pools); `Available Qty` would win if present.
- Market availability here accepts any supplier (DigiKey, LCSC or JLCPCB eligible), unlike
  `parts-bom` where DigiKey decides the row status (open item 6 above, addressed for this tool).
- **Not run live.** Market checks and alternative searches were exercised offline/mocked.
  First live run should be the user's: `--check-market --find-alternatives` on a real project.
- **First live run (user, runs/inv-earth-live-001, DigiKey only; LCSC/JLCPCB keys not configured):**
  GCM21BR71E225KA73L, LTC4331HUFD#PBF, LP591233MDRVREP, SBSPP1000472MXT → DigiKey available
  (cut tape eligible; T&R offers correctly fail on MOQ). MLX90640ESF-BAA-000-TU → silently
  `unknown`: schematic "Melexis" ≠ DigiKey "Melexis Technologies NV" (open item 5). **Fixed:**
  `providers.manufacturer_key()` removes trailing legal/descriptive words (Inc, NV, Technologies,
  Electronics, …) plus a small reviewed alias table (TI, ST, ADI, onsemi, Vishay brands);
  `identity()` uses it everywhere (search grouping, LCSC, stock). The MPN stays exact.
  `stock_report` now warns when DigiKey lists the MPN under another manufacturer instead of
  returning a silent unknown. Verified against the recorded MLX90640 DigiKey fixture (1235 pcs).
  No alternative search ran: the only R/C/L open line was available on the market (as designed);
  the report now lists such lines as "Not searched (…): available on the market".
  The market check now uses the matching stock C-code as the JLCPCB lookup lead when the schematic
  has no LCSC field. Tests: 196.
- `--alternatives-even-if-available` (user request, second sources for flight hardware): searches
  all R/C/L lines (purpose `second_source` for lines in stock or on the market, `replacement` for
  open lines); in-stock alternatives listed for every R/C/L line; DigiKey results report
  `other_manufacturers` and mark same-manufacturer candidates. 0 Ω jumpers skipped with a reason.
  Offline run on earth sensor: 9 searches drafted (7 second-source, 1 replacement, 0 Ω and ICs
  skipped). Not run live yet. Tests: 198.
- **Live second-source run (runs/inv-earth-live-003):** capacitors work: C1 4.7 µF 27 counted / 5 other
  manufacturers, C2 2.2 µF 17/6, C5 1 µF 24/5, C98 10 µF 8/3 (TDK CGA, KEMET …AUTO, Samsung, Taiyo
  Yuden; same-manufacturer Murata variants marked). Category filter 60/52 confirmed accepted live.
  **Failures:** every resistor search found 0 parts and C44 100 nF found 1. Cause: keyword value
  spelling. DigiKey writes "10k"/"620" and "0.1 µF"; the drafted requests said "10kOhm" and "100nF".
  **Fixed:** `inventory.catalog_values()` produces DigiKey spellings (R: 10k/620/2.7k/100m; C: pF
  below 10 nF, µF from 10 nF; L: nH/µH/mH), all parsing to the same exact value; one retry with
  the alternate spelling on a shortfall, keeping the better result (`value_spellings_tried`,
  `discovered` in the report). Tests: 200. Needs one live rerun to confirm resistors.
- Live run inv-earth-live-004 confirmed the spelling fix: R1 620 Ω 6 counted / 3 other mfrs,
  R4 2.7k 12/6, R6 10k 37/7, C44 0.1 µF 33/7; R27 110 Ω 1/1 (keyword "110" is fuzzy: 100 hits,
  most other values; honest shortfall).
- **DigiKey verification of in-stock candidates** (user: "JLC never mentions grade; DigiKey has the
  best system"): `inventory.verification_request()` + `verify_candidate()` screen the exact DigiKey
  record of each in-stock candidate with `requirements.screen()`; undeclared tolerance = placeholder
  limit, reported as not compared, never a full match; lifecycle must be Active for `match`;
  DigiKey-rejected candidates sort last and re-open the alternative search. CLI
  `--verify-stock-alternatives` (auto-online with other online flags), `--max-verify-lookups` 30.
  Tests hermetic now (CACHE_ROOT and credentials patched in the inventory tests). Tests: 203.
  Live (runs/inv-earth-live-005): 5 lookups; CL21B225KAFVPNE (Samsung, AEC-Q200), GCM188R71C105KA64D,
  GCM155R71H104KE02J (same manufacturer, marked), CRCW040210K0FKED (AEC-Q200) → match;
  GRM21BZ71E106KE15L → possible (commercial GRM, no AEC-Q200). Follow-up fix: undeclared resistor
  power is now reported (with DigiKey's rating) and blocks a full match, like undeclared tolerance.
  Next idea: use the original part's DigiKey record as the no-downgrade baseline when the schematic
  omits a rating (handoff item 3). Tests: 204.
- **Built (user request): original-part baseline.** `inventory.baseline_from_digikey()` reads the line's
  own MPN record (manufacturer must match; value conflict → not used, reported); `schematic_spec()`
  fills only undeclared tolerance/voltage/resistor power/dielectric/AEC-Q200 and records
  `provenance`. Used by stock screening, DigiKey verification of in-stock candidates and the drafted
  parts-search request. CLI `DigiKeyRecords`: one budget (`--max-verify-lookups` 40), memo per run,
  cache reuse within 24 h. Report: `requires …` per line with sources; ⚠ when no baseline.
  Also fixed Decimal exponent formatting ("1E+1%"). Tests: 207. Live (inv-earth-live-006): all 10
  R/C/L lines got baselines; R6 power from original → CRCW040210K0FKED match.
- **Phase B parametric value filter (user: fix R27 110 Ω shortfall).** `providers.parametric_filters()`
  stores `FilterOptions.ParametricFilters` per cached page (lenient field names: ParameterId/Id,
  ParameterName, FilterValues[ValueId/Id, ValueName, ProductCount]); `requirements.parametric_request()`
  picks the exact value (+ imperial package); `cli.parametric_pass()` reruns a short keyword
  ("resistor 0402") with `ParameterFilterRequest` only when the keyword pass falls short; results are
  merged and screened locally; 400/absent value → keyword results + reason. Request shape confirmed
  from a DigiKey forum post; response field names confirmed live (below). Old search caches have no `parametric_filters` → rerun with --online.
  `tests/test_parametric.py` (4). Tests: 211.
  **Confirmed live (runs/inv-earth-live-007):** response field names are right (ParameterId,
  ParameterName, FilterValues[ValueId, ValueName]); R27 110 Ω went from 1 counted / 1 manufacturer to
  8 counted / 4 manufacturers (KOA RK73H/RK73G, Vishay Dale CRCW…HP/RCS/TNPW, YAGEO AC…-7W, Panasonic
  ERJ-U02/PA2) after "+39 records" from the parametric pass. Other lines unchanged (keyword pass met
  the target, no extra calls).
- Next: (1) live run with LCSC/JLCPCB credentials; (2) read the raw JLCPCB
  `Parts Inventory on JLCPCB.xlsx` directly (XLSX reader exists; the raw export's column
  names are unverified); (3) optional per-package attrition table instead of one spare rule;
  (4) diode/transistor request drafting once the discrete profiles exist; (5) a helper to
  write the suggested C-codes into empty LCSC fields (same opt-in preview/apply model as
  `tools/fill_fields.py`).

## 2026-10-26: choose which lines get alternatives (Claude)

User request: let the user choose the components to search alternatives for, instead of only the
automatic rule.

- `inventory-check --alternatives-for R27,C2` (references or MPNs, comma-separated, repeatable,
  case-insensitive; MPN compared like matching). Only those lines are searched, also when in stock
  or available on the market (`purpose`: `second_source` if in stock, else `replacement`); they also
  get original-part baselines, in-stock alternatives and DigiKey verification. Implies
  `--find-alternatives`. Errors before any API call: unknown selector, a DNP/excluded reference,
  combination with `--alternatives-even-if-available` or `--no-find-alternatives`.
  A chosen non-R/C/L line is reported as "R/C/L only", not ignored. Open lines not chosen →
  `market_alternatives.status = not_selected` ("Not searched (…): not selected").
- Interactive: the yes/no question became a numbered pick list of the default candidate lines.
  Enter = none (safe default, no API calls), `a`/`y` = all listed, `e` = every R/C/L line, or
  numbers and/or references/MPNs (any BOM line). Invalid input is re-asked. Lines picked beyond the
  default set are prepared (baseline + in-stock candidates + DigiKey check) before searching.
- Code: `inventory.select_lines()`, `inventory_cli.pick_lines()`, `prepare()` closure in `run()`.
  Tests: `SelectionTests` (6). Tests: 217 in the sourcing/inventory suites (the full repo count
  is higher with jlcpcb_rules/refplane). Smoke-tested offline on earth-sensor data; not run live.
- **Docs updated 2026-10-26 (docs chat):** `docs/05-*` (pick-list answers, option row),
  `docs/06-*` ("Only the parts that matter" with `--alternatives-for`), `docs/09-*` (AI prompt),
  `docs/10-*` (selector errors), README command table, SOURCING.md "Chosen lines" paragraph,
  USER_GUIDE task row.

## 2026-10-26: independent Codex review (open issues)

- Review and offline reproductions: `runs/codex-review-20261026-001/review.md` and
  `reproduce.py` (local run artifacts, not committed). Implementation and design inputs
  were left unchanged.
- Full suite: 301 tests run, 300 passed, 1 existing skip. `git diff --check` passed.
  Earlier per-iteration test counts below are historical. The later dated entries also
  supersede old pending milestones for baselines, manufacturer aliases and phase B.
- Open sourcing findings: generic R/C/L grouping can discard stronger per-reference
  ratings; candidate verification falls back to another manufacturer when its own is
  absent; inventory groups/counts by MPN despite known manufacturer conflicts; explicit
  alternative selection prepares unchosen open lines before the selected line and can
  exhaust the shared DigiKey verification budget. All reproduced with synthetic inputs.
- Open reference-plane findings: boundary-start coverage changes when a trace is
  reversed; same-net blind vias on unrelated layers can exempt real trace gaps.
- KiCad 10.0.7 smoke check on temporary synthetic board copies accepted generated 4-layer
  ENIG rules and caught planted narrow tracks and drill-ring violations. This is not
  validation of every manufacturing rule or supplier capability number.
- No live supplier calls in this review. Next: fix the six findings with targeted offline
  regressions, then rerun the full suite. Details and exact source locations are in the report.

### F1/F2 follow-up review (2026-10-26)

The user limited further fixes/review to reference-plane F1/F2; inventory remains outside
the requested fix scope. Both original reproductions now give the expected results:
F1 = 5 mm in either direction, F2 = 0.6 mm despite an unrelated blind via. Full suite:
308 run, 307 passed, 1 existing skip; 56 are reference-plane tests.

One related F2 case remains open: the maximum netclass clearance of all reference nets
is applied to every plane's via exemption. A large clearance on a nonadjacent power plane
can therefore hide an unrelated GND gap. Reproduction and details:
`runs/codex-refplane-followup-20261026-001/review.md` and `reproduce.py` (local artifacts).
No implementation changes or supplier calls were made during this follow-up review.

**Fixed (Claude, 2026-10-26):** `refplane/check.py` now takes the netclass clearance per
reference layer, only from the reference nets filled on that layer. The follow-up reproduction
gives 1.0 mm in both cases. Regression: `test_other_plane_clearance_does_not_widen_exemption`.
Remaining by design: two reference nets on the same layer still share the larger clearance.
Full suite: 309 run, all OK. Inventory findings F3–F6 above are still open.

## 2026-10-27: parts-list (Claude)

User request: read a recommended-components list (CSV-like, exact MPNs + manufacturer) and find
the parts on DigiKey (LCSC/JLCPCB later); report availability, compare with stock, alternatives
for problem rows.

- `kicad_checker/sourcing/partslist.py`, command `parts-list LIST --output DIR [--online]
  [--boards N] [--quantity Q] [--stock LABEL=FILE] [--min-stock N] [--no-find-alternatives]`.
  Reads the list with `stockfile.load_stock(require_quantity=False)` (quantity column optional;
  new per-board quantity header aliases). One DigiKey exact lookup per row via `DigiKeyRecords`
  (shared cache, 24 h reuse, `--max-lookups` 60). `find_product()` → not_found / ambiguous /
  manufacturer_differs / found (suffix-normalized manufacturer). Availability from
  `service.stock_report` with LCSC/JLCPCB observations (`cli.lcsc_observations`,
  `jlc_observations`; C-code from list, stock match or LCSC result). Row status:
  available / stock_issues / not_active (lifecycle ≠ Active or discontinued/EOL) / identity states
  / no_mpn / not_checked.
- Problem rows (not_active, stock_issues), R/C/L only: requirements from the recommended part's own
  DigiKey record (`inventory.spec_from_product`), in-stock screening
  (`inventory.screen_stock_for_spec`) + DigiKey verification (`verify_candidate`), DigiKey search via
  `inventory_cli.market_alternatives(..., value=)` (new optional argument). Other categories: "review
  manually".
- Outputs: `parts-list.md`, `parts-list.json`, `parts-list.csv` (adds DigiKey PNs, best alternative).
- `tests/test_partslist.py` (4, seeded cache, mocked searches). Guide: `docs/12-parts-list.md`, row in
  `USER_GUIDE.md`. Not run live yet; README command table and SOURCING.md not updated (docs chat).

## 2026-10-27: inductor current ratings (Claude, reference-design item 1 of 4)

Context: the user copies vendor reference designs; inductors in DC-DC stages are the parts most
likely to break the circuit if substituted. Before this, inductor alternatives compared only
value, package and tolerance.

- Inductor ratings in every spec: `isat`, `irms` (rated current), `dcr`, `shielded`
  (True / False / "semi"). Sources in priority order: schematic fields (`Isat`, `Saturation Current`,
  `Irms`, `Rated Current`, `Current`, `DCR`, `Shielding`), then the original part's DigiKey record
  (`Current - Saturation (Isat)`, `Current Rating (Amps)`, `DC Resistance (DCR)`, `Shielding`;
  worst case of several listed values), and in parts-list the recommended part's record.
- Requests add `min` Isat/rated current, `max` DCR, `eq Shielded` when the original is shielded.
- No current rating known → no DigiKey search for that inductor (reason given), and in-stock
  candidates can never be a full `match`. Stock descriptions (LCSC '1.4A 110mΩ 2.1A') have unlabeled
  currents and are never guessed; shielding words are read.
- `requirements.evaluate_numeric`: '110mOhm Max' now accepted; 'Typ'/'Nom' values return unknown
  for min/max requirements (no guaranteed limit).
- Tests: `InductorRatingTests` (5) + 1 parts-list test. Tests: 227 in the cloud copy. Not run live (no
  inductor in the earth-sensor BOM). Docs: docs/12 updated; docs/05 and docs/06 should mention the
  inductor rules (docs chat).
- Remaining reference-design items: (2) vendor alternates columns checked first, (3) reference BOM
  formats (designators, Not Fitted/DNP, TI/ADI column names), (4) `--against circuit.json`
  copy check.

## 2026-10-27: reference-design BOM formats and vendor alternates (Claude, items 3 and 2 of 4)

- `stockfile`: new roles `references` (Designator, Reference Designator, RefDes…) and `fitted`
  (Fitted, Populate, DNP, Mount…); package aliases `PackageReference`, `PCB Decal`; `Manufacturer 1` /
  `… Part Number 1` map to the primary pair. `alternate_of()` detects alternate columns (`Alternate
  PartNumber`, `Alt Manufacturer`, `Manufacturer 2`, `Manufacturer Part Number 3`; prefixes
  alternate/alt/second source/substitute); alternate columns never become primary roles. Several
  MPNs in one cell (`;`, newline, ` / `, ` or `; a slash inside an MPN like `M24C64-DRMF3TG/K` is kept)
  → first is primary, the rest are alternates. Entries now carry `references`, `fitted`,
  `alternates` (also for stock files; harmless there).
- `partslist`: `fitting()` → `not_fitted` (Fitted/Populate false, quantity 0, DNP/Not Fitted text)
  or `not_a_part` (TI `!PCB…` rows, "Printed Circuit Board"); no lookups for those.
  `count_references()` gives the per-board quantity when there is no quantity column (`C1-C3, C7` = 4),
  and a note is written when quantity and designator count disagree. Vendor alternates are looked up
  when the primary is not_active / stock_issues / not_found / manufacturer_differs / ambiguous (or the
  alternate is in stock and the primary isn't); `resolution` = first alternate available at DigiKey or
  in stock → own search skipped. Report: Refs column, ✔ note, "Vendor alternates…" and "Not fitted"
  sections; CSV adds References and Vendor alternates. Alternates get DigiKey only (no LCSC/JLC yet).
- `tests/test_reference_bom.py` (5, synthetic TI- and ADI-style BOMs). Tests: 232 in the cloud copy.
  Built to common TI/ADI conventions without a real file: test with a downloaded eval BOM.
- Remaining: item 4 `--against circuit.json` (copy check), and the "reference-design part: substitution
  needs re-verification" marking for power-stage alternatives.
- **Item 4 done: `parts-list BOM --against DESIGN`** (project / netlist / circuit.json via
  `inventory_cli.load_design`). `compare_design()`: per fitted reference row → same_part (MPN) /
  vendor_alternate / substituted / value_differs (designator match with a different R/C/L value) /
  not_in_design; renumbered R/C/L found by value (Value column, else the reference part's DigiKey value)
  and package size. Substitutes: `substitution_verdict()` screens the design MPN's DigiKey record
  against the reference part's DigiKey ratings (`spec_from_product` + `verify_candidate`) → match /
  possible / rejected; non-R/C/L → "review" (datasheet/pinout). Every substitution carries the
  reference-design re-verification note (⚠); partial copies note "n of m positions found".
  Report section "Your schematic vs the reference BOM", JSON `against`. Tests: 3 more (237).
  All four reference-design items are done; none run live yet.
- 2026-10-27 later: `parts-list --dry-run [--preview-rows N]` prints the column mapping (ordered, with
  each role's use), ignored headers, notes for missing manufacturer/quantity/designator columns, the
  first rows with the planned action (look up / skip reason / +N alternates) and the lookup estimate;
  no DigiKey, no files, `--output` optional. `load_stock` now also returns `headers`. Tests: 234.

## 2026-10-27: independent review of the new component-search features (Codex)

- Scope: current `parts-list`, reference BOM parsing/vendor alternates, `--against`, and
  inductor-rating changes. Concurrent reference-plane changes were not reviewed here.
- Full offline suite: 339 run, 338 passed, one existing skip; `git diff --check` passed.
  No live supplier calls, credential access, design edits or implementation changes.
- Seven independently reproduced findings and suggested corrections are recorded in
  `runs/codex-sourcing-review-20261027-001/review.md`; `reproduce.py` and
  `reproductions.json` contain synthetic offline evidence (local run artifacts).
- Open: negative DNP-column booleans are inverted; grouped schematic substitutions verify
  only the first position; schematic same-part/vendor-alternate matching ignores manufacturer;
  one design position can satisfy multiple reference rows; semi-shielding is dropped from
  DigiKey requests; unreadable explicit per-board quantities become a default demand; and
  rejected/missing `--against` results do not affect the exit status.
- Next: fix these with targeted offline regressions, then rerun the full suite. Older
  inventory findings from 2026-10-26 remain separate; this review did not fix them.

### Resolution (Claude, 2026-10-27)

All seven fixed; `tests/test_review_20261027.py` holds each reproduction with the correct
assertion, and a copy of `reproduce.py` with every bug assertion evaluated independently reports
all seven as fixed.

- F1: `stockfile.parse_fitted(text, negative)`; `DNP`/`DNF`/`Do Not Populate`/`NoPop` headers are
  negative (yes/1/x = not fitted); "DNP"/"Not Fitted"/"Fitted" text keeps its meaning under any header.
- F2/F4: `compare_design()` rewritten. Expected positions = declared designators (else per-board
  quantity), allocated once across all rows: pass 1 declared designators that agree (same identity or
  same R/C/L value), pass 2 reference/alternate MPN elsewhere, pass 3 R/C/L value+size, pass 4 a
  conflicting part at the declared designator (labelled "designator only … could be unrelated", so a
  pasted circuit colliding with your own U1 is not silently compared). Every position is classified and
  substitutes are screened per distinct manufacturer+MPN; the worst position decides the row
  (`positions[]`, row `verdict` = worst). Missing positions → `incomplete` or `not_in_design`.
- F3: identity = manufacturer + MPN in the schematic match: `same_part` / `vendor_alternate` only with
  matching (suffix-normalized) manufacturers; other maker → `manufacturer_differs`; missing maker →
  `unconfirmed`. `inventory.verify_candidate()` no longer falls back to another manufacturer's record
  (`digikey.status = manufacturer_differs`; the older open fallback issue). Added reviewed aliases for
  makers DigiKey writes long (Samsung Electro-Mechanics, KOA Speer, Panasonic Industry, Würth
  Elektronik, Nexperia USA, Analog Devices/Maxim, Linear Technology).
- F5: new constraint op `in` (list of texts) in `requirements.validate_constraint`/`screen`;
  semi-shielded baselines emit `Shielding in [Shielded, Semi-Shielded]`.
- F6: `partslist.per_board_quantity()`: explicit quantity wins; blank cell → designator count or
  `--quantity` with a note; unreadable explicit cell → `demand_unknown` (status "quantity unreadable",
  exit 2). `parse_quantity` accepts `100pcs`, `4 ea`, `12 units`.
- F7: exit 0 only when every row is available/not fitted/not a part **and** `against.open == 0`
  (open = any row not `same_part`/`vendor_alternate`, including every substitution).
- Tests: 244 in the cloud copy (repo-wide count higher with jlcpcb_rules/refplane).

### Independent fix recheck (Codex, 2026-10-27)

- All seven original regression cases pass. Full suite: 346 run, 345 passed, one existing
  skip; `git diff --check` passed. No live supplier calls or implementation/test/design edits.
- Two independently reproduced follow-up findings remain:
  (R1) `compare_design()` shares a substitute verdict across different reference requirements
  (25 V substitute matches both 16 V and 50 V references, depending on row order);
  (R2) `verify_candidate()` records a manufacturer conflict but leaves a pre-existing stock
  `spec_status = match`, allowing it to suppress the inventory alternative search.
- Full locations, evidence and suggested corrections:
  `runs/codex-sourcing-recheck-20261027-001/review.md`, with `reproduce.py` and
  `reproductions.json` in the same local run directory. Next: fix R1/R2 with regressions,
  then rerun the full suite. The original seven-case results are distinct from these follow-ups.

## File map

| File | Responsibility |
| --- | --- |
| `kicad_checker/sourcing/requirements.py` | Strict request validation, units, package comparison, catalog constraint checks |
| `kicad_checker/sourcing/providers.py` | DigiKey bounded search/cache, normalized offers, stock imports, JLCPCB stock transport |
| `kicad_checker/sourcing/lcsc.py` | Official LCSC request signing and exact manufacturer/MPN stock lookup |
| `kicad_checker/sourcing/jlc_auth.py` | Unchanged signer copied from the supplied old agent |
| `kicad_checker/sourcing/service.py` | Pure candidate grouping, stock freshness/eligibility, distinct target count, report generation |
| `kicad_checker/sourcing/cli.py` | Search/stock CLI wiring, bounded cross-supplier lookups, cache orchestration |
| `kicad_checker/sourcing/bom.py` | Circuit-to-BOM grouping and per-part stock reports |
| `kicad_checker/sourcing/stockfile.py` | Stock CSV/XLSX reading, header and column detection |
| `kicad_checker/sourcing/inventory.py` | BOM lines, stock matching, spares, R/C/L spec parsing, in-stock alternatives, request drafts |
| `kicad_checker/sourcing/inventory_cli.py` | `inventory-check` prompts/flags, market check, DigiKey alternatives, reports |
| `tests/test_inventory.py` | 21 offline tests for the inventory check |
| `tests/test_sourcing.py` | 34 offline tests covering screening, identity, inventory, adapters, CLI and BOM integration |
| `tests/test_catalog_search.py` | 12 offline tests covering generic categories, real IC/connector fixtures, signed scalar/count criteria, API filter cache isolation and generic CLI |

Existing files changed narrowly: `cli.py` registers commands; `digikey.py` adds
keyword pagination/filter arguments while retaining old defaults and retry behavior;
README and `.env.example` document the additions. Existing checker evidence caches
and review rules are not rewritten.

## Older projects supplied by the user

Read as reference material, rather than as new user requests:

- `/home/erekle/Downloads/Comp agent-20261024T133901Z-1-001/Comp agent/HANDOFF_TO_CHATGPT.txt`
- The sibling `component agent/` source/tests and `review-agent/SKILL.md`.

The JLCPCB signer was reused unchanged and its published test vector is covered by
the new offline tests. The old JLCPCB detail endpoint/field contract was adapted
into a standard-library transport. The old one-page substring catalog search was
not ported: it could miss a valid part and incorrectly imply no match. Original
files were left untouched. The old project's full test suite was not executed:
its separate third-party dependencies are not installed in this checker environment.
The review-agent file is a review reference, not an installed skill or a spawned agent.

## Verification completed

```sh
python3 -m unittest discover -s tests
# 155 tests run: 154 passed, 1 existing skip.
python3 -m unittest discover -s tests -p test_sourcing.py
# 34 passed, no credentials/network.
python3 -m unittest discover -s tests -p test_catalog_search.py
# 12 passed, no credentials/network.
python3 -m compileall -q kicad_checker
git diff --check
```

The existing skip is a missing-credentials test that deliberately skips when a
local `.env` exists. No `.env` contents were displayed or changed.

CLI dry run and real generated offline reports were checked:

- `runs/sourcing-demo-20261024/sourcing.md`: one catalog-matching resistor,
  **zero current qualified candidates**, shortfall three due to old stock evidence.
- `runs/sourcing-stock-20261024/sourcing.md`: exact-part report using the existing
  checker cache; freshness issues remain visible.
- `runs/sourcing-regulator-20261024/sourcing.md`: a real recorded LDO matches
  explicit category/package/output/current/Iq criteria. Old stock stays unresolved;
  full parameter listings and the datasheet link are included.

**No authenticated supplier API call was made in this iteration.** DigiKey fixtures
are recorded older responses; new HTTP behavior uses mocks. LCSC signing/schema
was checked against current official docs. JLCPCB endpoint compatibility is inherited
from the old implementation, with mock/vector checks only. Do not describe all three
as successfully validated live.

## Known limits and next milestones

1. Validate read-only live calls with the user's supplier accounts, starting with
   the resistor example and a known LCSC/JLCPCB C-code. Verify LCSC key names match
   their portal; verify JLCPCB endpoint response schema, manufacturer identity, MOQ,
   assembly availability and Basic/Preferred enum semantics. Never print secrets or
   raw error bodies. Prefer sanitized real response fixtures for any repairs.
2. Improve search recall with DigiKey-discovered category/parameter filter IDs.
   Explicit numeric category IDs now reach the API. Further parametric filtering
   and automatic filter discovery remain future work. Search can report
   a shortfall because of its page budget, not because no suitable part exists.
3. Add baseline-MPN-to-requirements extraction for RLC with provenance and a review
   step. Currently `--replace MPN` excludes an original; the user/assistant still
   supplies explicit engineering requirements. An MPN alone cannot establish all
   circuit requirements. Do not silently downgrade voltage, power or qualification.
4. Add a reviewed manufacturer alias map for cross-supplier naming differences.
   Current matching is exact except case/whitespace; unmatched names remain unknown.
5. Add persistent stock history/observations to distinguish repeatedly stocked
   parts from one-time inventory. Currently “normally stocked” means DigiKey's
   explicit flag; it is not a forecast. Per-run reports preserve snapshots, caches
   retain only the latest result. No scheduled monitoring has been requested.
6. Integrate per-BOM-row alternative requirements and approved alternatives lists,
   then a friendly UI or natural-language request translation. BOM stock is implemented;
   automatic engineering requirements inference and BOM substitution are not.
7. Extend engineering validation for diodes, MOSFETs, ICs and connectors using
   manufacturer documents and pin/package mapping. Their catalog search is now
   supported; similar headlines alone still do not establish interchangeability.

## Catalog-count semantics after the all-category extension

The user explicitly requested support for all other DigiKey items. `kind` is now an
open label; built-in RLC/diode profiles remain special conveniences. Generic type
labels are not automatic classification rules. Explicit categories and named
parameters are the criteria. RLC category guards cannot be overridden by a generic
category filter. `value` and `tolerance_percent` shorthand remain RLC-only and are
rejected elsewhere rather than silently ignored.

`qualified_candidates` is retained for compatibility and counts catalog/stock
matches, with `target_basis: supplied_catalog_criteria_and_digikey_stock`. Diode
matches now count toward that catalog target too; this intentionally supersedes
the first iteration's blanket zero count. `engineering_status` remains
`requires_review` for every item, including RLC. Reports do not approve substitutions.

Credentials remain local through the existing loader. Only blank environment names
were added to `.env.example`. No order/purchase endpoint or design editing is exposed.
An existing untracked `Claude outputs/` folder was present before this work and was
not changed. No commit was created.
