# 3. Collect datasheets

Finds one datasheet PDF per part: from your project folder first, then the shared cache, then a
download. Useful before a design review, and required input for writing datasheet rules.

[← All guides](../USER_GUIDE.md) · Command: `datasheet-fetch`

## Run it

```sh
python3 -m kicad_checker datasheet-fetch runs/board-001/circuit.json --output runs/board-001-ds
```

Open `runs/board-001-ds/datasheets.md`: which PDF was used for each MPN and where it came from.

By default only active parts are included. R/C/L datasheets rarely add anything DigiKey
doesn't state; add `--all` when you need them.

## Search order

1. **Project docs:** `docs/`, `Docs/`, `datasheets/` next to the root schematic, subfolders
   included, hidden folders such as `.history` skipped. A PDF matches when its name contains
   the MPN, its name equals DigiKey's datasheet file name, or its text lists the MPN. Last, a
   file named after the part family matches: `DS_stm32h743vi.pdf` for `STM32H743VIH6` (a prefix
   of at least 8 characters and ¾ of the MPN; the ordering-code suffix is not checked).
   `run` searches `docs/` next to the `.kicad_pro` and in every parent folder up to the git root.
   A design that is not in a git repository gets only its own folder and the one above it. The
   home folder is never searched, so `~/Documents` is not mistaken for project documents.

   A PDF whose text names 3 or more different MPNs of this design is a reference schematic, a
   BOM or a board specification, not a datasheet: it is not matched by its text (its file name
   still counts) and `datasheets.md` lists it. Without this, NVIDIA's carrier-board schematics
   stood in for the datasheets of the connectors and level shifters they use.

   A match by text or by family name does not tie the file to this exact part (an application
   note or an MCU datasheet can mention another part's number). Those rows read
   `found (verify)`: open the PDF once and confirm it.
2. **Shared cache:** `cache/datasheets/` in the checker folder (PDFs stored by hash, with extracted
   text), or `~/.cache/kicad_checker/` when installed with pip; `KICAD_CHECKER_CACHE` overrides.
3. **Download** from DigiKey's datasheet link (run `digikey-fetch` first): https first, 60 s
   limit, real PDFs only. TI links that go through a redirect page (`suppproductinfo.tsp`) are
   tried as the direct `www.ti.com/lit/ds/symlink/<part>.pdf` first. Some manufacturers refuse
   scripted downloads (Nexperia: HTTP 403): save those PDFs into `Docs/`.

## Datasheets in the project

`run` keeps project-specific datasheets with the project (turn it off with `--no-project-datasheets`;
`datasheet-fetch` does the same with `--save-to PROJECT_DIR`):

```
board/
├── board.kicad_pro
└── datasheets/
    ├── TPD4E02B04QDQARQ1.pdf      copied from the shared cache or a download, named by MPN
    └── missed/
        └── MISSED.md              MPN, parts, where to get it, why it failed
```

- PDFs already in your own docs folders are left where they are.
- Download a missing PDF by hand (Nexperia, Semtech and some others refuse scripts), save it into
  `datasheets/missed/` with the MPN in the file name, and run again: it is found, moved to
  `datasheets/<MPN>.pdf` and dropped from `MISSED.md`. When nothing is missing, `MISSED.md` and the
  empty `missed/` folder are removed.
- `datasheets/` is one of the folder names the search reads, so the next run finds everything there.
- Don't want the PDFs in git? Add `datasheets/` to the design repo's `.gitignore`, or delete the folder.

## Options

| Option | Use |
| --- | --- |
| `--docs DIR` | Search this folder instead of the defaults (repeatable) |
| `--offline` | Never download; project docs and cache only |
| `--all` | Include R/C/L parts |
| `--digikey-cache DIR` | DigiKey cache with datasheet URLs (default `cache/digikey`) |
| `--cache DIR` | Shared PDF cache (default `cache/datasheets`) |

## Tips

- Keep your project's PDFs in `docs/` beside the `.kicad_pro`. If you convert them to
  Markdown for an AI assistant, keep the same file stem (`lp5912-ep.pdf` + `lp5912-ep.md`).
- Two local files matching the same MPN → `needs_review`. Remove or rename the stale one.
- A failed download prints the URL. Fetch it by hand into `docs/` and run again.
- Without `pdftotext`, matching by text inside the PDF is skipped (file names still work).

**Next:** [4. Check datasheet requirements](04-rules-review.md)
