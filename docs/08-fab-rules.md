# 8. Check the PCB against fabrication limits

Generates KiCad 10 custom DRC rules for your board's stackup from three rule layers, then
checks what DRC can't express with a `preflight`. Offline, no keys.

| Layer | What it holds | File | Default |
| --- | --- | --- | --- |
| **Fab profile** | What one manufacturer can build | `fab_rules/fabs/<fab>.json` | `jlcpcb` |
| **Design class** | Manufacturer-independent requirements (IPC-6012 / IPC-2221 Class 2 or 3) | `fab_rules/classes/ipc-class2.json`, `ipc-class3.json` | none |
| **House rules** | Your company's own practice | `fab_rules/house/default.json` | `default` |

For each requirement the **strictest** value of the three applies, and the DRC rule name says
which layer set it: `JLC via: hole min 0.15mm`, `IPC C3 via: hole min 0.2mm`,
`House drill: via hole off the 0.05mm drill step`. JLCPCB is the reference profile, not a
dependency: any fab can be described in the same format.

[← All guides](../USER_GUIDE.md) · Commands: `python3 -m fab_rules install | preflight | generate | presets | fabs`

## Run it

1. In KiCad set the stackup: **Board Setup → Physical Stackup** (copper per layer, board
   thickness, copper finish, mask colour). The limits depend on all of them.
2. Install the rules next to the board:

   ```sh
   python3 -m fab_rules install ~/projects/board/board.kicad_pro                  # JLCPCB, house rules
   python3 -m fab_rules install ~/projects/board/board.kicad_pro --class 3        # + IPC Class 3 values
   python3 -m fab_rules install ~/projects/board/board.kicad_pro --fab my-fab.json --house none
   ```

3. Board-level checks:

   ```sh
   python3 -m fab_rules preflight ~/projects/board/board.kicad_pro
   ```

4. In KiCad reopen Board Setup (rules reload) and run DRC. Headless:
   `kicad-cli pcb drc --severity-all --format json -o drc.json board.kicad_pcb`
5. Copy the minimums listed in the `.kicad_dru` header into **Board Setup → Constraints** so the
   router uses them too.

Re-run `install` after any stackup or layer change. `preflight` tells you when the installed
rules no longer match the board or the chosen layers.

The `.kicad_dru` header and `preflight.txt` list the layers used, every value that did not come
from the fab profile, values ignored because they were looser than the fab's, and every
requirement **not checked** because the fab profile does not publish it. Not checked is never a pass.

## Reading DRC results

| Severity | Meaning |
| --- | --- |
| error | Beyond the fab's process limit, or below a design-class or house minimum |
| warning | Paid option, fab recommendation, or silkscreen legibility |

Choose how strict with `--tier`:

| `--tier` | Beyond limit | Paid option |
| --- | --- | --- |
| `tiered` (default) | error | warning |
| `standard` | error | error (budget build: nothing paid) |
| `advanced` | error | not reported |

Decided to pay for something? Silence just that: `--accept small_via,via_in_pad` (keys:
`small_via`, `hdi`, `via_in_pad`, `backdrill`).

## The rule files

All three use the requirement IDs in [`fab_rules/requirements.json`](../fab_rules/requirements.json)
(about 100, each with a kind, a description and whether a fab profile must have it). The JSON is
nested by the ID's parts: `via.hole_min` is `{"via": {"hole_min": 0.15}}`. Copper-weight tables
such as `trace_space.multilayer_inner` map oz to mm.

**Fab profile.** A `fab` block (`id`, `name`, `short` label for rule names, `source`, `snapshot`,
`preset_prefix`) and the values the fab publishes. A profile must have the required IDs (layer
counts, thickness range, trace/space, core clearances, drill and via minimums, annular ring, mask
dam); everything else is optional and its checks are skipped when missing. Paid-option
thresholds (`cost` kind) and process facts (`fab` kind, e.g. which finishes allow micro drills)
live only here. To add a fab: copy `fabs/jlcpcb.json`, change the numbers from that fab's
capability page, keep the `source` and `snapshot`, delete what it does not publish, and pass
`--fab <id>` (or the file path). `python3 -m fab_rules fabs` lists the installed profiles.

**Design class.** `classes/ipc-class2.json` and `ipc-class3.json` are shipped **empty** on purpose:
enter each value from your copy of IPC-6012 / IPC-2221 with the clause in the `clauses` map. A class
file may only set `min`, `max` and `min_table` requirements, and a value applies only where it is
stricter than the fab's. Select it with `--class 2`, `--class 3` or `--class path.json`.

**House rules.** `house/default.json` holds the practice this project started with: drill tools in
0.05 mm steps with sizes rounded up (`drill_step`), and a tented via ring at least 0.1 mm from a
same-net SMD pad (`assembly`). Copy and change it, pass `--house path.json`, or `--house none` to
switch those checks off.

## What preflight adds

Board size, thickness and layer count; mask colour and finish restrictions; castellated holes,
HDI, backdrill, gold fingers; drill-step rounding (a 0.16 mm hole is drilled at 0.2 mm — is the
ring still OK?) when the house rules give a drill step; and per-BGA fanout feasibility (pad gap,
ENIG need, tracks between balls, cheapest fanout from the fab's via sizes and cost tiers).
Vias beside SMD pads: same net closer than the house value when tented (`via_pad`), a mask strip
below the fab's dam when untented (`via_mask`, solder wicking), and untented vias closer than the
fab's SMD pad-to-pad minimum to another net's pad (`via_bridge`). Each location (pad, net, gap,
via position) is listed. `--json` for scripts; the JSON has a `layers` block.

## Your own rules

Put them **below the `END` marker** in the `.kicad_dru`. `install` keeps them on regeneration,
and because they come later they override the generated ones. `--merge` keeps existing hand-written
rules when installing over an old file; `--force` replaces them (backup kept). Files written by the
older `jlcpcb_rules` are recognised and regenerated in place. Your netclass clearances (e.g. an HV
class) still apply.

## Other commands

```sh
python3 -m fab_rules install board.kicad_pro --dry-run                 # show, don't write
python3 -m fab_rules generate --layers 4 --finish ENIG                 # rules for a profile, no board
python3 -m fab_rules generate --board board.kicad_pcb -o x.kicad_dru
python3 -m fab_rules presets --fab jlcpcb                              # rebuild fab_rules/presets/jlcpcb/
python3 -m fab_rules fabs                                              # list fab profiles
```

Ready-made JLCPCB files for common stackups are in [fab_rules/presets/jlcpcb/](../fab_rules/presets/jlcpcb/).
Override any detected value with `--layers --outer-oz --inner-oz --thickness --finish --mask`.
`python3 -m jlcpcb_rules ...` still works and means the same as `python3 -m fab_rules ...`.

## Limits

- V-cut copper clearance, same-net spacing, impedance and hatched-pour grid are not checked.
- FR-4 only. No aluminium, Rogers/PTFE or flex.
- BGA analysis is fanout feasibility only, not assembly (PCBA) limits.
- JLCPCB snapshot: 2026-10-25. When JLC changes a number, edit `fab_rules/fabs/jlcpcb.json` and re-run `install`.
- Only one fab profile ships so far. The engine reads others, but a second real profile has not been
  written yet (open item in the [project plan](project-plan.md)).
- The KiCad 10-only rules (mask dam, via fill/cap, backdrill, BGA, press-fit) still need
  confirming on a real KiCad 10 DRC run.

Rule-engine details, the full table of checks and known JLC contradictions:
[fab_rules/README.md](../fab_rules/README.md).

**Next:** [11. Check reference planes under your traces](11-reference-plane.md)
