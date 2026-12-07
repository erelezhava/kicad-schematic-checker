# 16. Set fields and compare runs

Two helpers for the fix-and-recheck loop: write the part data you decided on into the
schematic, and see exactly what changed between two runs before you commit.

[← All guides](../USER_GUIDE.md) · Commands: `set-fields`, `compare`

## set-fields: write your own values by reference

```sh
python3 -m kicad_checker set-fields ~/projects/board/board.kicad_pro \
    IC2.MPN=STM32L412CBU6TR IC2.Manufacturer=STMicroelectronics R36.MPN=ERJ-2GEJ330X     # preview
python3 -m kicad_checker set-fields ~/projects/board/board.kicad_pro ... --apply              # write
```

Or many parts at once from a CSV with a `Reference` column and one column per field (a cell may
hold several references, `"C141, C142"`):

```csv
Reference,MPN,Manufacturer
"C141, C142",GRM1555C1H120JA01D,Murata Electronics
U20,RadNano_27G,<maker>
```

```sh
python3 -m kicad_checker set-fields ~/projects/board/board.kicad_pro --csv parts.csv --apply
```

How field names are read:

| You write | What changes |
| --- | --- |
| `MPN`, `Manufacturer` (or any accepted spelling, see [guide 1](01-schematic-check.md)) | Every field of that role on the symbol: settles conflicting fields too (J6 `524352271` / `0524352271`). A symbol without one gets a hidden field named the way the project already names it (`PRT.NUM`, `MPN` …) |
| `PRT.NUM`, `Mfr. Part No.` … (a specific spelling) | Same as above, but a missing field is added with your spelling |
| Any other name (`Description`, `Footprint`, `Checker_ExemptionReason` …) | That exact field; added hidden when missing |

Safety: preview by default; an unknown reference stops the run before anything is written;
`Reference` cannot be set; refuses while KiCad has the project open (close KiCad, or at least the
schematic editor); every file must still parse before any is written, then each is replaced in one
step; line endings are kept; `--backup` keeps `*.kicad_sch.bak-<time>`. After changing a
`Footprint` or `Value`, run Update PCB from Schematic (F8) in KiCad.

## compare: what changed between two runs

```sh
python3 -m kicad_checker compare board_report_R0 board_report_R1
```

Writes `compare-board_report_R0.md` (and `.json`) into the newer report folder and prints it:

- **Connectivity:** nets that were joined (`/GBE/GBE_MDI0_N + GBE_MDI0_N → GBE_MDI0_N: J1.184, J10.1`),
  nets that were split, renamed nets, split nets fixed / new / still open, pins added or removed
- **Parts:** added and removed references; Value, Footprint, MPN, Manufacturer and DNP changes per part;
  field changes grouped (`Manufacturer added on 261: C1–C3, C5, …`)
- **Results:** ERC counts per type, and the status counts of every step both runs have

Only the report folders are read, never the design. Run it before a commit: it shows what the
commit really holds. On the first real board it showed that a pin believed "connected" had only
got a no-connect flag.
