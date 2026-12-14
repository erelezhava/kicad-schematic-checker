# M1 · PCB DRC and DFM coverage: JLCPCB reference profile

Milestone M1 of the [project plan](project-plan.md). One row per requirement ID in
[`requirements.json`](../fab_rules/requirements.json). The JLCPCB profile
([`fabs/jlcpcb.json`](../fab_rules/fabs/jlcpcb.json)) supplies the numbers; the table is
written so another fab profile can reuse it with its own values.

**Reference build:** 4 layers, 1 oz outer / 0.5 oz inner, 1.6 mm, ENIG, green mask, fab profile
`jlcpcb`, no design class, default house rules, tier `tiered`, no accepted paid options.

**Status on 2026-12-14:** steps 1 (inventory) and 2 (map each requirement to a check) are done.
Step 3 has started: six fixture boards cover 8 requirement IDs and all pass in KiCad 10.0.9
(results below). The other DRC rows are still unverified.

## Step 1 · Source check against the JLCPCB capability page (2026-12-14)

Compared every value in `fabs/jlcpcb.json` (snapshot 2026-10-25) with
<https://jlcpcb.com/capabilities/pcb-capabilities>.

- **Changed:** `hdi.laser_blind_hole_max` is 0.125 mm on the page (blind vias 0.075-0.125 mm,
  laser-drilled and copper-filled). The profile had 0.15 mm. Corrected; the 4-, 6- and 8-layer
  presets were regenerated.
- **Same:** every other value with a page source.
- **Not on the page (source to confirm):** `drill.micro_finishes` (ENIG/OSP for 0.1 mm drills: the
  page states only the 1.0 mm board limit), `drill.plated_slot_min_conflict` (the page now lists
  0.5 mm for 2-layer and 0.35 mm for multilayer as separate values, so the "conflict" warning may be
  obsolete), `via.free_small_hole_below` / `via.free_small_hole_diameter_min` (0.3/0.45 mm price
  step), `copper_oz.inner_paid`, `copper_oz.outer_2L_paid`, `layers.review_above`,
  `bga.fanout_trace_min` (3 mil fanout trace).
- **Conflicts the page still has:** board thickness 4.5 mm in the table vs 3.2 mm in the FAQ;
  heavy copper 4.5 oz in the table vs 3 oz in the FAQ. Both stay warnings.

### Requirements on the page that the engine does not know yet

These have no requirement ID, so nothing checks them. They are gaps for M2.

| Requirement on the page | JLC value | Proposed ID | How it could be checked |
| --- | --- | --- | --- |
| Pad to track (1 oz) | 0.1 mm, 0.09 mm locally at BGA pads | `clearance.pad_to_track` | DRC physical_clearance, pad vs track, different nets. Today the copper clearance rule covers pads too, but at the track spacing (0.09 mm on multilayer boards), so a 0.09 mm pad-to-track gap outside a BGA passes |
| BGA pad to trace | 0.1 mm (0.09 mm multilayer) | `bga.pad_to_trace` | DRC, BGA-pad condition |
| NPTH pad annular ring | 0.45 mm | `annular_ring_npth_pad.min` | DRC assertion on NPTH pads with copper |
| Castellated hole to board edge | 1 mm | `castellated.hole_to_edge_min` | Preflight (hole position vs outline) |
| Mask opening to neighbouring trace | 0.09 mm | `soldermask.opening_to_trace` | Preflight (mask aperture geometry); no KiCad constraint |
| Filled (plugged) via to other mask openings | 0.35 mm | `via.plugged_to_opening` | Preflight |
| HDI trace/space | 3/3 mil standard, 2.7/2.7 mil extreme | `hdi.trace_space` | DRC on HDI boards |
| HDI board size | min 5 x 5 mm | `board_size.hdi_min` | Preflight |
| Thin board (< 0.8 mm) maximum size | 599 x 497 mm | `board_size.thin_max` | Preflight |
| Board under 0.6 mm | manual review | `thickness.review_below` | Preflight info |
| Plated edge | 10 x 10 mm min, 0.6 mm thick, ENIG | `plated_edge.*` | Preflight (needs plated-edge detection) |
| Hatched pour grid | 0.25 mm width and spacing | `zones.hatch_min` | Preflight (zone hatch settings) |
| Backdrill dielectric, safety distance, drill oversize | 0.15 mm, 0.2 mm, +0.2 mm | `backdrill.*` | Preflight, partly |
| V-cut board thickness, cut spacing | 0.6 mm min; 2 mm (3 mm recommended) | `vcut.*` | Preflight, needs V-cut lines marked |
| Solder mask expansion | 1:1 since June 2025 | `soldermask.expansion` | Review item: `via_mask` uses the board's own mask expansion; with 1:1 the opening is the pad, which changes the computed web |
| Tolerances: track ±20 %, hole +0.13/-0.08 mm, press-fit ±0.05 mm, position ±0.075 mm, thickness ±10 % (±0.1 mm under 1 mm), outline ±0.1/0.2 mm | — | `tolerance.*` | Info for margins (impedance, press-fit, mechanical fit) |
| Controlled impedance | 4+ layers, even count, ±10 % (±5 % on request) | `impedance.*` | Info; ties into the stackup and refplane work |
| Panel: mouse bites, tooling edge, panel spacing, V-cut panel size | various | — | Out of scope (panel, not board) |
| Blind slots, trace coils, copper/aluminium core, RF materials | various | — | Out of scope (not FR-4 rigid or not a KiCad DRC feature) |

## Step 2 · Requirement to check

Columns: **JLC value** as in the profile after today's check (copper tables per oz) ·
**Page** = same / changed / not on page / house · **Ref build** = applies to the reference build
(n/a ref = only for other stackups, but still needs a fixture before the profile is fully covered) ·
**Check** = what reports a violation · **Evidence today** = existing offline test ·
**Status**.

Status meanings: *Verified in KiCad 10.0.9* = a fixture board run through the normal review path
reports the violation and does not report the control at the limit · *Unverified in KiCad* = the rule is generated and unit-tested as text, but no
board has shown KiCad 10 reporting it · *Verified (unit test)* = the check is Python-only and a test
exercises the violation and the control · *Gap* = nothing reports a violation · *Engine reads the
wrong ID / ignores the value* = works today only because two values happen to be equal or fixed ·
*Source to confirm* = value not found on the capability page.

| Requirement ID | JLC value | Page | Ref build | Check | Evidence today | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `trace_space.multilayer_inner` | 0.5 oz: 0.09; 1 oz: 0.09; 2 oz: 0.15 | same | yes | DRC error: `track: inner min width`, `clearance: inner copper min` | `test_trace_space_by_stackup`, `fixture m1_inner_copper`, `m1_track_width` | Verified in KiCad 10.0.9 |
| `trace_space.multilayer_outer` | 1 oz: 0.09; 2 oz: 0.15 | same | yes | DRC error: `track: outer min width`, `clearance: outer copper min` (physical_clearance, different nets) | `test_trace_space_by_stackup`, `fixture m1_outer_copper`, `m1_track_width` | Verified in KiCad 10.0.9 |
| `trace_space.two_layer_outer` | 1 oz: 0.1; 2 oz: 0.16; 2.5 oz: 0.2; 3.5 oz: 0.25; 4.5 oz: 0.3 | same | n/a ref | DRC error (1-2 layer boards) | `test_trace_space_by_stackup` | Unverified in KiCad |
| `clearance.copper_to_routed_edge` | 0.2 | same | yes | DRC error: `edge: copper to routed edge` (edge_clearance); castellated and edge-connector pads exempt | `fixture m1_edge` | Verified in KiCad 10.0.9 |
| `clearance.copper_to_vcut` | 0.4 | same | if V-cut | Manual: comment in the rule file only. KiCad cannot tell a V-cut edge from a routed one |  | Gap: not checked |
| `clearance.inner_pth_hole_to_copper` | 0.3 | same | yes | DRC error: `clearance: inner PTH hole to copper` |  | Unverified in KiCad |
| `clearance.inner_via_hole_to_copper` | 0.2 | same | yes | DRC error: `clearance: inner via hole to copper` |  | Unverified in KiCad |
| `clearance.npth_to_track` | 0.2 | same | yes | DRC error: `clearance: NPTH to copper` (physical_hole_clearance) |  | Unverified in KiCad |
| `clearance.pth_to_track` | 0.28 | same | yes | DRC error: `clearance: PTH hole to copper (outer)` |  | Unverified in KiCad |
| `clearance.pth_to_track_recommended` | 0.35 | same | yes | None: value is loaded but no rule uses it |  | Gap: no advisory rule |
| `clearance.same_net_track_spacing` | 0.25 | same | yes | None |  | Gap: not checked |
| `clearance.smd_pad_to_pad_diff_net` | 0.15 | same | yes | DRC error: `clearance: SMD pad to SMD pad`; Preflight `via_bridge`, `bga` pad gap | `test_other_net_untented_bridge` | Unverified in KiCad |
| `clearance.via_hole_to_track` | 0.2 | same | yes | DRC error: `clearance: via hole to copper` (hole_clearance); Preflight `bga` via fit | `fixture m1_hole_spacing` | Verified in KiCad 10.0.9 |
| `drill.max_drilled` | 6.3 | same | yes | DRC warning: `note: hole above 6.3mm is CNC-routed` |  | Unverified in KiCad |
| `drill.micro_finishes` | ENIG, OSP | not on page | n/a ref | Condition for micro drills. The page states only the 1 mm board limit; ENIG/OSP came from the earlier snapshot | `test_micro_drill_needs_thin_enig_or_osp` | Source to confirm |
| `drill.micro_max_board_thickness` | 1 | same | n/a ref | Condition for micro drills (rule selection) | `test_micro_drill_needs_thin_enig_or_osp` | Verified (unit test) |
| `drill.min_1L` | 0.3 | same | n/a ref | DRC error (1-layer boards) | `test_single_layer` | Unverified in KiCad |
| `drill.min_micro` | 0.1 | same | n/a ref | Rule reads via.micro_hole_min (same 0.1 mm today) |  | Engine reads the wrong ID |
| `drill.min_multilayer` | 0.15 | same | yes | DRC error: `drill: plated hole min`, but the rule reads via.hole_min (same 0.15 mm today) |  | Unverified; engine reads the wrong ID |
| `drill.npth_min` | 0.5 | same | yes | DRC error: `drill: NPTH hole min` |  | Unverified in KiCad |
| `drill.npth_slot_min` | 1 | same | yes | DRC error: `drill: NPTH slot min width` |  | Unverified in KiCad |
| `drill.pad_hole_to_hole` | 0.45 | same | yes | DRC error: `drill: pad hole to pad hole min` |  | Unverified in KiCad |
| `drill.plated_slot_min_2L` | 0.5 | same | n/a ref | DRC error (1-2 layer boards) |  | Unverified in KiCad |
| `drill.plated_slot_min_conflict` | 0.5 | not on page | yes | DRC warning: `check: plated slot under 0.5mm`. The page now gives 0.5 mm (2-layer) and 0.35 mm (multilayer) as separate rows, so the conflict may be resolved |  | Source to confirm |
| `drill.plated_slot_min_multilayer` | 0.35 | same | yes | DRC error: `drill: plated slot min width` |  | Unverified in KiCad |
| `drill.press_fit_max` | 2 | same | if press-fit | As press_fit_min |  | Unverified in KiCad |
| `drill.press_fit_min` | 0.55 | same | if press-fit | DRC error: `drill: press-fit hole`, plus `press-fit: needs a multilayer ENIG board` |  | Unverified in KiCad |
| `drill.slot_length_to_width` | 2 | same | yes | DRC error: `drill: slot length at least 2x its width` |  | Unverified in KiCad |
| `drill.via_hole_to_hole` | 0.2 | same | yes | DRC error: `drill: hole to hole min` (hole_to_hole) | `fixture m1_hole_spacing` | Verified in KiCad 10.0.9 |
| `via.diameter_min` | 0.25 | same | yes | DRC error: `via: diameter min` (via_diameter) | `fixture m1_via_size` | Verified in KiCad 10.0.9 |
| `via.diameter_over_hole_min` | 0.1 | same | yes | DRC error: `via: annular ring min` (annular_width = half); house drill-step ring check | `fixture m1_via_size` | Verified in KiCad 10.0.9 |
| `via.diameter_over_hole_preferred` | 0.15 | same | yes | DRC warning: `recommended: via diameter >= hole + 0.15mm` |  | Unverified in KiCad |
| `via.free_hole_min` | 0.2 | same | yes | DRC warning (tiered): `paid: via hole under 0.2mm`, `paid: plated hole under 0.2mm`; Preflight `paid` | `test_tiers`, `test_accept_silences_one_paid_option` | Unverified in KiCad |
| `via.free_small_hole_below` | 0.3 | not on page | yes | DRC warning: `paid: via hole under 0.3mm needs diameter >= 0.45mm`. The capability page shows only 'preferred min via hole 0.2 mm'; the source of the 0.3/0.45 price step is not recorded |  | Source to confirm |
| `via.free_small_hole_diameter_min` | 0.45 | not on page | yes | As free_small_hole_below |  | Source to confirm |
| `via.hole_min` | 0.15 | same | yes | DRC error: `via: hole min`; Preflight `vias` | `fixture m1_via_size` | Verified in KiCad 10.0.9 |
| `via.micro_diameter_min` | 0.2 | same | n/a ref | As micro_hole_min |  | Unverified in KiCad |
| `via.micro_hole_min` | 0.1 | same | n/a ref | DRC error when the board allows micro drills | `test_micro_drill_needs_thin_enig_or_osp` | Unverified in KiCad |
| `via.plugged_hole_max` | 0.5 | same | if plugged | DRC error: `mask plug: plugged via hole max` |  | Unverified in KiCad |
| `via.via_in_pad_free_from_layers` | 6 | same | yes | Severity of `via-in-pad: via in SMD pad must be Filled + Capped`; Preflight `paid` | `test_via_in_pad_respects_board_default_fill` | Unverified in KiCad |
| `via.via_in_pad_hole_max` | 0.55 | same | if filled vias | As via_in_pad_hole_min |  | Unverified in KiCad |
| `via.via_in_pad_hole_min` | 0.15 | same | if filled vias | DRC error: `via-in-pad: filled via hole` |  | Unverified in KiCad |
| `annular_ring_pth.multilayer_1oz_min` | 0.15 | same | yes | DRC error: `PTH: annular ring min` (annular_width) | `test_annular_ring_by_stackup` | Unverified in KiCad |
| `annular_ring_pth.multilayer_1oz_recommended` | 0.2 | same | yes | DRC warning: `recommended: PTH annular ring` (assertion, assumes a centred hole) |  | Unverified in KiCad |
| `annular_ring_pth.two_layer_1oz_min` | 0.18 | same | n/a ref | DRC error (1-2 layer boards) | `test_annular_ring_by_stackup` | Unverified in KiCad |
| `annular_ring_pth.two_layer_1oz_recommended` | 0.25 | same | n/a ref | DRC warning (1-2 layer boards) |  | Unverified in KiCad |
| `annular_ring_pth.two_oz_min` | 0.254 | same | n/a ref | DRC error (2 oz copper) | `test_annular_ring_by_stackup` | Unverified in KiCad |
| `castellated.board_min_mm` | 10, 10 | same | if castellated | Preflight error `castellated` | `test_castellated_needs_size_and_thickness` | Verified (unit test) |
| `castellated.board_thickness_min` | 0.6 | same | if castellated | Preflight error `castellated` | `test_castellated_needs_size_and_thickness` | Verified (unit test) |
| `castellated.hole_min` | 0.5 | same | if castellated | DRC error: `drill: castellated hole min` |  | Unverified in KiCad |
| `castellated.hole_to_hole_min` | 0.5 | same | if castellated | DRC error: `castellated: hole to hole min` |  | Unverified in KiCad |
| `hdi.buried_hole_extreme_min` | 0.1 | same | if HDI | DRC error: `HDI: buried via hole` |  | Unverified in KiCad |
| `hdi.buried_hole_max` | 0.55 | same | if HDI | As buried_hole_extreme_min |  | Unverified in KiCad |
| `hdi.buried_hole_min` | 0.15 | same | if HDI | DRC warning: `paid: buried via hole under 0.15mm` |  | Unverified in KiCad |
| `hdi.laser_blind_hole_max` | 0.125 | changed | if HDI | DRC error: as laser_blind_hole_min. Page: 0.075-0.125 mm; profile had 0.15 mm, corrected |  | Value fixed; unverified in KiCad |
| `hdi.laser_blind_hole_min` | 0.075 | same | if HDI | DRC error: `HDI: laser blind/micro via hole` |  | Unverified in KiCad |
| `hdi.min_layers` | 4 | same | yes | DRC error below 4 layers, paid warning at 4+; Preflight `hdi` | `test_hdi_and_backdrill_need_four_layers` | Unverified in KiCad |
| `backdrill.board_thickness_min` | 0.8 | same | yes | As backdrill.min_layers |  | Unverified in KiCad |
| `backdrill.hole_max` | 0.5 | same | if backdrill | As backdrill.hole_min |  | Unverified in KiCad |
| `backdrill.hole_min` | 0.2 | same | if backdrill | DRC error: `backdrill: through hole` |  | Unverified in KiCad |
| `backdrill.min_layers` | 4 | same | yes | DRC error below the limits, paid warning otherwise; Preflight `paid` | `test_hdi_and_backdrill_need_four_layers` | Unverified in KiCad |
| `soldermask.colors` | green, purple, red, yellow, blue, white, black | same | yes | Preflight error `mask`; generate refuses an unknown colour |  | Unverified (no test) |
| `soldermask.dam_1oz` | 0.1 | same | yes | DRC warning: `mask: dam (web) min` (solder_mask_sliver); Preflight `via_mask`, `bga` | `test_mask_dam_by_color_and_copper` | Unverified in KiCad |
| `soldermask.dam_1oz_black_white` | 0.13 | same | n/a ref | As dam_1oz (black/white mask) | `test_mask_dam_by_color_and_copper` | Unverified in KiCad |
| `soldermask.dam_2oz` | 0.2 | same | n/a ref | As dam_1oz (2 oz copper) | `test_mask_dam_by_color_and_copper` | Unverified in KiCad |
| `silkscreen.line_width_min` | 0.15 | same | yes | DRC warning: `silk: text stroke min`, `silk: line width min` |  | Unverified in KiCad |
| `silkscreen.pad_to_silk` | 0.15 | same | yes | DRC warning: `silk: silkscreen to pad min` (silk_clearance) |  | Unverified in KiCad |
| `silkscreen.text_height_min` | 1 | same | yes | DRC warning: `silk: text height min` |  | Unverified in KiCad |
| `silkscreen.text_width_to_height` | 6 | same | yes | DRC warning: `silk: text stroke at least 1/6 of text height` |  | Unverified in KiCad |
| `bga.fanout_trace_min` | 0.0762 | not on page | if BGA | Preflight `bga` info (tracks between balls). The page no longer mentions a 3 mil fanout trace; it gives 0.09 mm pad-to-trace locally for BGA |  | Source to confirm |
| `bga.pad_enig_below` | 0.25 | same | n/a ref | DRC error without ENIG; Preflight `bga` | `test_bga_enig_rule_only_without_enig`, `test_04_pitch_without_enig` | Unverified in KiCad |
| `bga.pad_min` | 0.2 | same | if BGA | DRC error: `BGA: pad min` (needs the BGA pad property); Preflight `bga` | `test_04_pitch_without_enig` | Unverified in KiCad |
| `bga.pitch_guide` | table | not on page | if BGA | Preflight `bga` info. Source is JLC's BGA blog, not the capability page | `test_08_pitch_dogbone_with_free_vias` | Info only |
| `smd_pad_min` | 0.25 | same | yes | DRC warning: `pad: SMD pad smaller than 0.25mm x 0.25mm` |  | Unverified in KiCad |
| `board_size.hdi_max` | 576, 469 | same | if HDI | Preflight error `size` |  | Unverified (no test) |
| `board_size.max` | table | same | yes | Preflight error `size` |  | Unverified (no test) |
| `board_size.max_note` | table | same | yes | Preflight warning `size` (special large sizes) |  | Unverified (no test) |
| `board_size.min_fr4` | 3, 3 | same | yes | Preflight error `size` |  | Unverified (no test) |
| `finish_restrictions.hasl_not_below_thickness` | 0.4 | same | n/a ref | Preflight error `finish` | `test_hasl_on_thin_board_and_thickness` | Verified (unit test) |
| `finish_restrictions.hasl_not_hdi_from_layers` | 6 | same | n/a ref | Preflight error `finish` |  | Unverified (no test) |
| `finish_restrictions.osp_not_single_sided` | yes | same | n/a ref | Preflight error `finish` |  | Unverified (no test) |
| `finish_restrictions.plated_edge_requires` | ENIG | same | if plated edge | None: value is loaded but nothing reads it |  | Gap: not checked |
| `layers.allowed` | 1..32 (17 values) | same | yes | generate refuses; Preflight error `layers` | `test_unsupported_stackups_raise` | Verified (unit test) |
| `layers.review_above` | 10 | not on page | yes | Preflight info `layers` (above 10 layers) |  | Source to confirm |
| `thickness.max` | 4.5 | same | yes | Preflight error `thickness` |  | Unverified (no test) |
| `thickness.max_conflict` | 3.2 | same | yes | Preflight warning `thickness` (FAQ says 3.2 mm) |  | Unverified (no test) |
| `thickness.min` | 0.4 | same | yes | Preflight error `thickness` | `test_hasl_on_thin_board_and_thickness` | Verified (unit test) |
| `thickness.standard` | 0.4, 0.6, 0.8, 1.0, 1.2, 1.6, 2.0 | same | yes | Preflight warning `thickness` (non-standard value) | `test_hasl_on_thin_board_and_thickness` | Verified (unit test) |
| `thickness.thick_from` | 2.5 | same | yes | Preflight error `thickness` (2.5 mm+ needs 12+ layers) |  | Unverified (no test) |
| `thickness.thick_min_layers` | 12 | same | yes | As thick_from |  | Unverified (no test) |
| `copper_oz.inner` | 0.5, 1, 2 | same | yes | Preflight error `copper` |  | Unverified (no test) |
| `copper_oz.inner_default` | 0.5 | same | yes | None: the profile default (0.5 oz) is hard-coded in profile.py |  | Engine ignores the value |
| `copper_oz.inner_paid` | 2 | not on page | yes | Preflight warning `paid`. The page lists 2 oz inner without saying it costs extra |  | Source to confirm |
| `copper_oz.outer_2L` | 1, 2, 2.5, 3.5, 4.5 | same | n/a ref | Preflight error `copper` |  | Unverified (no test) |
| `copper_oz.outer_2L_conflict_max` | 3 | same | n/a ref | Preflight warning `paid` (FAQ: up to 3 oz) |  | Unverified (no test) |
| `copper_oz.outer_2L_paid` | 2.5, 3.5, 4.5 | not on page | n/a ref | Preflight warning `paid` |  | Source to confirm |
| `copper_oz.outer_multilayer` | 1, 2 | same | yes | Preflight error `copper`; generate refuses | `test_unsupported_stackups_raise` | Verified (unit test) |
| `material` | FR-4 | same | yes | Info only (profile is FR-4) |  | Info only |
| `drill_step.rounding` | up | house | yes | Documented only: the code always rounds up |  | Engine ignores the value |
| `drill_step.step` | 0.05 | house | yes | House DRC warning `drill: via hole off the 0.05mm drill step` and error `drill: via ring below`; Preflight `drill_step` | `test_drill_step_rounding_breaks_ring`, `test_drc_rules_contain_step_checks` | Unverified in KiCad |
| `drill_step.via_grid_check_max` | 0.6 | house | yes | Upper hole size for the DRC step check | `test_drc_rules_contain_step_checks` | Unverified in KiCad |
| `assembly.via_to_smd_pad_same_net_tented` | 0.1 | house | yes | Preflight warning `via_pad` | `test_same_net_tented_below_min_warns`, `test_same_net_tented_at_min_is_ok` | Verified (unit test) |

## Summary

| Status | Rows |
| --- | --- |
| Verified in KiCad 10.0.9 (fixture board, review path) | 8 |
| Verified (unit test, Python-only check) | 9 |
| Unverified in KiCad (rule generated, needs a fixture run) | 67 |
| Gap: in the profile but nothing checks it | 4 (`clearance.pth_to_track_recommended`, `clearance.copper_to_vcut`, `clearance.same_net_track_spacing`, `finish_restrictions.plated_edge_requires`) |
| Engine reads the wrong ID or ignores the value | 4 (`drill.min_multilayer`, `drill.min_micro`, `copper_oz.inner_default`, `drill_step.rounding`) |
| Source to confirm | 8 |
| Info only | 2 |
| **Total requirement IDs** | **102** (60 apply to the reference build) |
| Page requirements with no ID yet | 15 board-level rows above (plus panel and out-of-scope items) |

**Highest risk for M2 (a clean report despite a violation):**
1. Every DRC row is unverified until KiCad 10 reports it on a fixture. The KiCad 10-only constraints
   (solder_mask_sliver, via filling/capping, backdrill, BGA pad property, press-fit) are the least
   certain.
2. Pad to track: on multilayer boards the copper clearance rule accepts 0.09 mm everywhere, while
   JLC asks 0.1 mm except locally at BGA pads.
3. Mask opening to trace 0.09 mm and the 1:1 mask expansion: the solder-mask checks may compute the
   wrong web.
4. NPTH pad annular ring 0.45 mm and castellated hole 1 mm from the edge: not checked.

## Step 3 · Fixtures in KiCad 10

`tools/m1_fixtures.py` builds one small 4-layer board per requirement group with KiCad's own Python
module (pcbnew). Each has a different-net item 0.01 mm below the limit and a control exactly at the
limit; the limit is read from the active rule layers, so the fixtures work for any fab profile. The
fixture project sets netclass clearance and Board Setup minimums to zero and ignores dangling
tracks, so only the generated fab rules can report anything. `expect.json` names the rule that must
report the violating nets and must not report the control.

```sh
/usr/bin/python3 tools/m1_fixtures.py fixtures-out            # needs KiCad 10 (pcbnew)
python3 -m kicad_checker run fixtures-out/m1_edge/m1_edge.kicad_pro --checks fab --offline -y   # each fixture
python3 tools/m1_fixtures.py --compare fixtures-out            # PASS/FAIL per fixture
```

### Results, 2026-12-14 (KiCad 10.0.9, checker eea8bb1 + fixture tool, fab profile jlcpcb, reference build)

| Fixture | Requirement IDs | Limit (JLC) | Below limit | At limit | Result | Also reported |
| --- | --- | --- | --- | --- | --- | --- |
| `m1_outer_copper` | `trace_space.multilayer_outer[1]` | 0.09 mm | 0.08 mm gap reported by `JLC clearance: outer copper min 0.09mm` | not reported | PASS | — |
| `m1_inner_copper` | `trace_space.multilayer_inner[0.5]` | 0.09 mm | 0.08 mm gap on In1.Cu reported by `JLC clearance: inner copper min` | not reported | PASS | — |
| `m1_track_width` | `trace_space.multilayer_outer[1]`, `[inner 0.5]` | 0.09 mm | 0.08 mm tracks reported by `JLC track: outer/inner min width` | not reported | PASS | — |
| `m1_via_size` | `via.hole_min`, `via.diameter_min`, `via.diameter_over_hole_min` | 0.15 / 0.25 / 0.1 mm | 0.14 mm hole, 0.24 mm diameter, 0.08 mm diameter-minus-hole reported | not reported | PASS | `JLC paid` via-size warnings, `House drill` step warning and ring error for off-step holes, `JLC recommended` via diameter: all expected for such small vias |
| `m1_hole_spacing` | `drill.via_hole_to_hole`, `clearance.via_hole_to_track` | 0.2 / 0.2 mm | 0.19 mm reported by `JLC drill: hole to hole min` and `JLC clearance: via hole to copper` | not reported | PASS | — |
| `m1_edge` | `clearance.copper_to_routed_edge` | 0.2 mm | 0.19 mm reported by `JLC edge: copper to routed edge` | not reported | PASS | — |

Notes:
- With JLC's numbers, `via.diameter_min` (0.25) equals `via.hole_min` (0.15) plus the minimum
  diameter-minus-hole (0.1), so a via below the diameter minimum always breaks one of the other two
  as well; the fixture records the diameter rule firing, not that it is the only one.
- Not yet covered by fixtures: PTH and NPTH holes and slots, annular ring of plated pads, SMD and BGA
  pads, solder mask, silkscreen, via-in-pad, plugged and backdrilled vias, HDI, castellated and
  press-fit pads. Those need footprints with pads and the KiCad 10 fabrication properties; next.
