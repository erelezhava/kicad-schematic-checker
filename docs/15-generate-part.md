# Generate a KiCad library part from a datasheet

Give your assistant the exact orderable MPN and the manufacturer's pin table, package drawing
and recommended PCB land pattern. A local PDF is sufficient. Ask it to follow this guide.

## Agent workflow

1. Identify the manufacturer and package suffix. Inspect the actual drawing, including its view,
   unit, pin-one mark and package applicability. Record document ID or filename, revision and page
   or figure in both source fields. Request the missing drawing if the package is ambiguous.
2. Make a JSON specification following [the synthetic example](../examples/library/demo.json).
   Transcribe the pin table and land numbering independently. Include NC and power pins. Select
   pin electrical types from documented functions. List pins in desired top-to-bottom order on each side.
3. Use millimetres, body centre as origin, and the PCB seen from above, with X right and Y down.
   Convert bottom-view drawings before entering pad centres. Record the source view and conversion in
   land_source. Use recommended copper land dimensions. Lead dimensions alone are insufficient.
4. Check applicability before generating. This version supports a single rectangular symbol unit,
   a centred rectangular package body, and one axis-aligned rectangular top-side SMD pad per terminal.
   Every pad receives a matching paste and mask aperture using KiCad defaults. If the drawing needs
   holes, slots, custom mask or paste, rotated lands, keepouts, or mechanical pads, report the
   unsupported feature. Omitting it would produce a different footprint.
5. Run the command below with a fresh destination. Compare the result against the source again,
   especially terminal 1, numbering direction, pad pitch, row span and exposed pads. Report the
   source references and unresolved items to the engineer.

## Run the synthetic example

```sh
python3 -m kicad_checker generate-part examples/library/demo.json --output runs/demo-part
kicad-cli sym export svg runs/demo-part/DemoSensor.kicad_sym -o runs/demo-part/preview
kicad-cli fp export svg runs/demo-part/DemoSensor.pretty -o runs/demo-part/preview
```

The output includes the symbol library, footprint library and source specification. To try the pair
in a project, add the .kicad_sym and .pretty libraries in KiCad's respective library managers.
Use the specification's id as the footprint library nickname so the symbol resolves its footprint.

These are draft library parts. The generator checks terminal IDs and copper collisions. Review
the fabrication outline, add a courtyard and assembly/polarity markings appropriate to the part,
and verify paste, mask and assembly clearances before release. A successful export establishes
that KiCad can read the files. Source citations are recorded as provided and require review.
