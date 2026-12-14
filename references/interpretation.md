# XRD Interpretation Notes

Use this reference after confirming that the x axis is `2theta` and its unit is
degrees. If the axis is `theta`, detector channel, or radian, convert it before
using the reported d-spacing and Scherrer values.

## Peak Quantities

For wavelength `λ` in angstrom and Bragg angle `θ = (2theta / 2)`, use:

```text
d = λ / (2 sin θ)
B = K λ / (β cos θ)
```

Here `B` is the apparent crystallite size, `K` is the dimensionless shape
factor (0.9 in the script), and `β` is FWHM in radians. The output table calls
`B` `apparent_crystallite_size_nm` to make the model dependence explicit.

These values are screening estimates unless the analysis also accounts for:

- Instrument broadening measured with a standard.
- Microstrain and size broadening models.
- The actual crystallite shape and a justified shape factor.
- Overlapping reflections and an appropriate profile fit.
- Sample displacement, zero offset, absorption, and preferred orientation.

The script estimates FWHM from half-height crossings of a baseline-corrected
trace. Leave the value out of a conclusion when the half-height point is hidden
by an overlapping peak or cannot be reached before the data boundary.

## Peak Detection

Default peak acceptance uses prominence and height relative to the strongest
point in each trace, plus a minimum separation along the x axis. These are
display-oriented defaults, not universal phase-analysis thresholds.

When tuning:

- Increase `--smooth-window` for noisy data, then verify that narrow peaks remain.
- Increase `--peak-prominence` or `--min-peak-height` to remove noise peaks.
- Increase `--min-peak-distance` for visibly broad or overlapping peaks.
- Set `--baseline none` when the background should remain in the plotted and
  measured intensities.
- Use `--show-raw --show-baseline` to audit whether preprocessing moved a peak.

## Phase Identification

Peak matching alone is insufficient for a definitive phase assignment. A
defensible match normally checks:

- A complete set of expected reflections rather than selected matches.
- Relative intensities, while accounting for preferred orientation and texture.
- Instrument geometry, sample holder, and possible impurity phases.
- Peak shifts that may arise from solid solution, strain, temperature, or zero
  offset.
- Database/card or publication identifiers and their source.

Failure to match every expected reflection in a complex pattern does not by
itself prove an impurity. Conversely, matching a few strong reflections does not
prove that the proposed phase is the major component.

## Reference Peak CSV

Minimum valid file:

```csv
position
28.54
47.48
56.41
```

Recommended file:

```csv
position,label,intensity
28.54,Cu PDF 04-0836 (111),100
47.48,Cu PDF 04-0836 (220),55
56.41,Cu PDF 04-0836 (311),25
```

Use the database's 2theta positions computed for the same wavelength. Keep a
separate reference file for each wavelength when the position shifts materially.

## Plotting and Reporting

For stacked plots, disclose per-trace normalization and vertical offset. Do not
present normalized area or normalized maximum intensity as absolute counts.
Silent clipping, aggressive smoothing, and background subtraction can change
perceived FWHM and relative intensities.

Include in a methods note or caption:

- Radiation/wavelength and scan range.
- Smoothing and baseline method with parameters.
- Peak-search thresholds if peaks are highlighted.
- Whether traces were normalized or offset.
- Phase reference identifiers when phases are annotated.
