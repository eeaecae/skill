---
name: xrd-analysis
description: Analyze common powder XRD data (CSV, TXT, XY, DAT, XRDML) to detect peaks, calculate d-spacing, FWHM, and Scherrer size, and generate normalized or stacked SVG plots. Use for diffraction trace processing and publication figures; do not use it for unsupported binary instrument formats or claim phase identification without reference data.
---

# XRD Analysis and Plotting

Use the bundled deterministic script for routine processing. Confirm the x-axis
meaning and units before interpreting or comparing samples.

## Workflow

1. Inspect the supplied files and identify the 2theta/intensity columns. If the
   files are binary `.raw`, `.brml`, or have no readable tabular/XML structure,
   ask for a CSV/TXT/XY export or XRDML instead.
2. Run the analyzer with sensible defaults. Defaults assume Cu K-alpha
   (`1.5406 Å`), 2theta in degrees, a 5-point Savitzky-Golay smooth, SNIP
   baseline removal, and per-trace maximum normalization.
3. Open the SVG and inspect the peak table. Adjust smoothing, baseline, or peak
   thresholds when peaks are missed, split, or dominated by baseline artifacts.
4. Report the preprocessing parameters and wavelength with any FWHM, d-spacing,
   or crystallite-size values. State that Scherrer sizes are apparent values.
5. Only assign phases after comparison with an ICDD/COD-type database or
   user-supplied reference peaks. Do not infer a unique phase from peak positions
   alone.

## Analyze and Plot

Run from this skill directory:

```bash
python scripts/xrd_analyze.py sample1.csv sample2.txt \
  --labels "Control" "Annealed" \
  --title "XRD patterns before and after annealing" \
  --out-dir results --prefix annealing
```

Common adjustments:

```bash
# No smoothing or baseline subtraction
python scripts/xrd_analyze.py sample.txt --smooth-window 1 --baseline none

# Stronger background suppression and visible raw/baseline traces
python scripts/xrd_analyze.py sample.txt --baseline snip --snip-iterations 50 \
  --show-raw --show-baseline --annotate-peaks

# Overlay traces without automatic vertical offsets
python scripts/xrd_analyze.py a.csv b.csv --labels A B --offset 0

# Explicit columns when automatic discovery is ambiguous (zero-based)
python scripts/xrd_analyze.py export.txt --x-column 1 --y-column 2

# Use a non-copper wavelength and adjust the Scherrer shape factor
python scripts/xrd_analyze.py sample.xrdml --wavelength 1.78897 --scherrer-k 0.9
```

The script writes an SVG plot, processed data CSV, peak table CSV, and a JSON
summary. It uses only the Python standard library and works headlessly. Use the
Python executable available in the current environment; if plain `python` is not
on `PATH`, use the environment-provided Python path instead of installing
dependencies.

## Reference Peaks

Pass `--reference-csv` to draw reference sticks. The CSV needs a header and at
least a position column; phase labels and relative intensities are optional:

```csv
position,label,intensity
28.54,Cu (111),100
47.48,Cu (220),55
56.41,Cu (311),25
```

Accepted position headers are `position`, `two_theta`, `two_theta_deg`, and
`2theta`. Accepted label headers are `label`, `phase`, and `name`. If reference
peaks came from a database, preserve the card/reference identifier in the
phase label or final report.

## Output Checks

Before returning results:

- Confirm the plotted x range matches the input and no data block was truncated.
- Check that labeled peaks align with local maxima in the plotted trace.
- Treat FWHM from overlapping or near-edge peaks as unreliable.
- Do not compare Scherrer sizes across samples unless measurement geometry,
  instrumental broadening, and shape factor are comparable.
- Mention any axis conversion, normalization, smoothing, or baseline choice.

For equations, phase-identification criteria, and interpretation limits, read
[references/interpretation.md](references/interpretation.md) when the request
involves physical interpretation rather than plotting alone.
