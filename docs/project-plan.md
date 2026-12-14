# KiCad Checker project plan

Each part tracks its own capabilities and milestones. The combined review command collects schematic and PCB findings in one report. When a milestone closes, record its date, checker revision, evidence, measured result and remaining gaps under the relevant part. [Combined run guide](13-run-all.md)

## 1. Schematics

The checker extracts the saved schematic, runs ERC, checks component identification and descriptions, and evaluates pin connections and component properties against documented requirements. For STM32 designs, it compares schematic nets with the CubeMX pin configuration. [Review workflow](../AGENT_GUIDE.md) · [MCU pin checks](14-mcu-pins.md)

**Next milestone:** open for selection. The archived schematic review lists candidate improvements to net-level checks and reusable part rules. Recheck those candidates against the current implementation before scheduling them. [Archived schematic review](../archive/CLAUDE_REVIEW_2026-10-05.md)

## 2. PCB

The checker generates stackup-specific fabrication rules, runs KiCad DRC and performs fabrication preflight checks. It also checks reference-plane continuity under selected traces. The rule engine is manufacturer-independent: requirements have neutral IDs ([`requirements.json`](../fab_rules/requirements.json)), and three layers supply the values: a fab profile (JLCPCB is the reference profile), an optional design class (IPC Class 2/3) and house rules. The strictest value applies, and every rule names the layer that set it. The milestones below cover fabrication. Further return-path work is open for prioritization. [Fab rules guide](08-fab-rules.md) · [Rule engine and known limits](../fab_rules/README.md) · [Reference-plane guide](11-reference-plane.md)

**Done 2026-12-14 · Manufacturer-independent rule layers.** `jlcpcb_rules` became `fab_rules` (the old name still works). JLC data moved to `fabs/jlcpcb.json`; the drill-step and via-to-pad team practices moved to `house/default.json`; `classes/ipc-class2.json` and `ipc-class3.json` exist but are empty until values are entered from the standard. Evidence: rules for 36 JLC profiles and preflight on the castellated fixture are identical before and after, except header lines, markers, and the two house-rule names (`JLC drill:` became `House drill:`). A minimal fab profile with only the required IDs generates rules and lists everything else as not checked.

| Milestone | Status | Deliverable and acceptance |
| --- | --- | --- |
| M1 · Measure PCB DRC and DFM coverage | In progress: steps 1-2 done 2026-12-14 ([coverage table](m1-coverage.md)) | A coverage table per requirement ID, filled for the JLCPCB reference profile. Every requirement the profile publishes has reproducible evidence or a documented gap. |
| M2 · Close the highest-priority gaps | Proposed, depends on M1 | Select missed fabrication errors and misleading reports from M1. For each selected fix, rerun the board that exposed it and its compliant control. Record the observed report and update the coverage table. |
| M3 · Second fab profile | Open: fab not chosen yet | Write a second real fab profile from its published capability page. Demonstrate that the same fixtures produce the expected result under both profiles, and list the requirement IDs the second fab adds or leaves unpublished. Prefer the fab that will build flight hardware. |
| M4 · Design-class values | Open: needs the standard | Fill `classes/ipc-class3.json` (and Class 2) from IPC-6012 / IPC-2221 with clause references. The M1 fixtures then show which rules the class tightens. |

### M1 · PCB DRC and DFM coverage baseline

**Manufacturer independence.** The coverage table is keyed by requirement ID, not by one fab's page. Fixtures take their limit from the active profile (just below the limit, at the limit), so the same fixtures test the engine for any fab. The JLCPCB profile supplies the numbers for this milestone.

**Reference build.** Use the four-layer rigid FR-4 stackup with 1 oz outer and 0.5 oz inner copper, 1.6 mm thickness, ENIG and green solder mask, fab profile `jlcpcb`, no design class, default house rules. Start with routed edges, the default `tiered` policy and no accepted paid options. Four layers let us exercise both inner and outer copper. [Rule preset](../fab_rules/presets/jlcpcb/jlc_4L_1oz-0.5oz_1.6mm_ENIG_green.kicad_dru) · [JLCPCB profile](../fab_rules/fabs/jlcpcb.json)

1. **Inventory the requirements.** Start from `requirements.json` and the fab's published capability table (JLCPCB rigid boards, reconciled with the snapshot dated 2026-10-25). For each requirement ID record the source section, date, units, applicable limit and conditions. Add IDs the engine does not know yet. Mark conflicting source values for confirmation. House-rule and design-class values are separate rows with their own source.
2. **Map each requirement to a check.** Identify the built-in KiCad DRC check, generated rule, preflight check or manual inspection that would detect it. Start with outer and inner trace width and spacing, holes and slots, annular rings, copper to edge, mask dams, silkscreen, board dimensions and finish restrictions. Include feature-dependent cases such as via-in-pad when the profile permits them.
3. **Exercise the normal review path.** Use small, shareable fixtures with one deliberate violation and a compliant control, with the limit read from the profile. For numeric limits, include geometry exactly at the boundary. Run `python3 -m kicad_checker run BOARD.kicad_pro --checks fab --offline -y` with a real KiCad 10 CLI. Record the checker revision, CLI version, fab profile and snapshot, fixture, expected result, observed result and report location.
4. **Check what reaches the engineer.** Follow the finding from `03_fab/drc.json` or `03_fab/preflight.txt` to `summary.md`. Check severity, the layer label in the rule name, affected object or location where available, and whether a paid option is distinguishable from a fabrication error. Record missed violations, false alarms on controls, exclusions, skipped checks and requirements listed as not checked.

**First fixture.** Place two different-net outer-layer tracks far from pads and edges. Set their copper gap just below the sourced minimum. Repeat at the minimum. Inspect the reported rule name and measured gap so a coincidental violation from another rule cannot satisfy the test.

#### Coverage record

Use one row per requirement and applicable condition. Split inner and outer copper or paid and standard options when they have different limits.

| Requirement and source | Applicable profile and limit | Check or rule | Fixture and expected result | Observed finding and report | Coverage or gap |
| --- | --- | --- | --- | --- | --- |
| `trace_space.multilayer_outer[1]` (outer, different-net spacing) | Enter sourced minimum for reference build | Generated physical clearance rule | Below limit flags the pair. At the minimum the pair clears this rule. | Pending KiCad 10 run | Unverified |

**Acceptance.** Mark a row verified when the violating fixture produces the expected finding and the compliant control clears that finding. For every other applicable row, record the missing evidence, checker limitation, source conflict or reporting defect and its consequence for the engineer. Summarize verified and gap counts against the full applicable inventory. Rank the gaps for M2, starting with boards that can receive a clean report despite a fabrication violation.

## 3. Parts inventory

The checker compares the populated BOM for a requested build quantity with inventory supplied by the engineer. It reports shortages, checks exact-part availability by supplier, and screens alternative parts against explicit requirements. [Inventory guide](05-inventory-check.md) · [Sourcing guide](../SOURCING.md)

**Next milestone:** open for selection. The sourcing handoff records delivered work, verification results and outstanding supplier checks. [Sourcing handoff](../SOURCING_HANDOFF.md)
