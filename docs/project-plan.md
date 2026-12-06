# KiCad Checker project plan

Each part tracks its own capabilities and milestones. The combined review command collects schematic and PCB findings in one report. When a milestone closes, record its date, checker revision, evidence, measured result and remaining gaps under the relevant part. [Combined run guide](13-run-all.md)

## 1. Schematics

The checker extracts the saved schematic, runs ERC, checks component identification and descriptions, and evaluates pin connections and component properties against documented requirements. For STM32 designs, it compares schematic nets with the CubeMX pin configuration. [Review workflow](../AGENT_GUIDE.md) · [MCU pin checks](14-mcu-pins.md)

**Next milestone:** open for selection. The archived schematic review lists candidate improvements to net-level checks and reusable part rules. Recheck those candidates against the current implementation before scheduling them. [Archived schematic review](../archive/CLAUDE_REVIEW_2026-10-05.md)

## 2. PCB

The checker generates stackup-specific JLCPCB rules, runs KiCad DRC and performs fabrication preflight checks. It also checks reference-plane continuity under selected traces. The milestones below cover fabrication. Further return-path work is open for prioritization. [JLCPCB rules and known limits](../jlcpcb_rules/README.md) · [Reference-plane guide](11-reference-plane.md)

| Milestone | Status | Deliverable and acceptance |
| --- | --- | --- |
| M1 · Measure PCB DRC and DFM coverage | Planned | A requirement-by-requirement coverage table for the profile below. Every applicable requirement has reproducible evidence or a documented gap. |
| M2 · Close the highest-priority gaps | Proposed, depends on M1 | Select missed fabrication errors and misleading reports from M1. For each selected fix, rerun the board that exposed it and its compliant control. Record the observed report and update the coverage table. |
| M3 · Extend coverage to a second fabrication profile | Proposed, depends on M2 | Choose a profile that changes a published limit. Demonstrate that the same geometry produces the expected result under both profiles and inventory the requirements newly applicable to the second one. |

### M1 · PCB DRC and DFM coverage baseline

**Reference build.** Use the existing four-layer rigid FR-4 preset with 1 oz outer and 0.5 oz inner copper, 1.6 mm thickness, ENIG and green solder mask. Start with routed edges, the default `tiered` policy and no accepted paid options. Four layers let us exercise both inner and outer copper. The preset and capability snapshot are already in the repository. [Rule preset](../jlcpcb_rules/presets/jlc_4L_1oz-0.5oz_1.6mm_ENIG_green.kicad_dru) · [Capability snapshot](../jlcpcb_rules/capabilities.json)

1. **Inventory the requirements.** Start from JLCPCB's published rigid-board capability table and reconcile it with the repository snapshot dated 2026-10-25. Record the source section, date, units, applicable limit and conditions. Include omitted requirements. Mark conflicting source values for confirmation, and identify team-practice thresholds separately. Record why a requirement falls outside the profile.
2. **Map each requirement to a check.** Identify the built-in KiCad DRC check, generated rule, preflight check or manual inspection that would detect it. Start with outer and inner trace width and spacing, holes and slots, annular rings, copper to edge, mask dams, silkscreen, board dimensions and finish restrictions. Include feature-dependent cases such as via-in-pad when the profile permits them.
3. **Exercise the normal review path.** Use small, shareable fixtures with one deliberate violation and a compliant control. For numeric limits, include geometry exactly at the boundary. Run `python3 -m kicad_checker run BOARD.kicad_pro --checks jlcpcb --offline -y` with a real KiCad 10 CLI. Record the checker revision, CLI version, fixture, expected result, observed result and report location.
4. **Check what reaches the engineer.** Follow the finding from `03_jlcpcb/drc.json` or `03_jlcpcb/preflight.txt` to `summary.md`. Check severity, affected object or location where available, and whether a paid option is distinguishable from a fabrication error. Record missed violations, false alarms on controls, exclusions and skipped checks.

**First fixture.** Place two different-net outer-layer tracks far from pads and edges. Set their copper gap just below the sourced minimum. Repeat at the minimum. Inspect the reported rule name and measured gap so a coincidental violation from another rule cannot satisfy the test.

#### Coverage record

Use one row per requirement and applicable condition. Split inner and outer copper or paid and standard options when they have different limits.

| Requirement and source | Applicable profile and limit | Check or rule | Fixture and expected result | Observed finding and report | Coverage or gap |
| --- | --- | --- | --- | --- | --- |
| Outer-layer, different-net trace spacing | Enter sourced minimum for reference build | Generated physical clearance rule | Below limit flags the pair. At the minimum the pair clears this rule. | Pending KiCad 10 run | Unverified |

**Acceptance.** Mark a row verified when the violating fixture produces the expected finding and the compliant control clears that finding. For every other applicable row, record the missing evidence, checker limitation, source conflict or reporting defect and its consequence for the engineer. Summarize verified and gap counts against the full applicable inventory. Rank the gaps for M2, starting with boards that can receive a clean report despite a fabrication violation.

## 3. Parts inventory

The checker compares the populated BOM for a requested build quantity with inventory supplied by the engineer. It reports shortages, checks exact-part availability by supplier, and screens alternative parts against explicit requirements. [Inventory guide](05-inventory-check.md) · [Sourcing guide](../SOURCING.md)

**Next milestone:** open for selection. The sourcing handoff records delivered work, verification results and outstanding supplier checks. [Sourcing handoff](../SOURCING_HANDOFF.md)
