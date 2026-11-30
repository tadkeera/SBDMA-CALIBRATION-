# Scientific Remediation — Protocol 2.1.1

## Scope
This patch applies source-level corrections to the HPLC LC-2050C protocol and both scoring runtimes. It does not approve or alter numeric acceptance limits.

## Changes

1. **T04 GPV** — removed `dev_100`, which was mathematically identically zero because the 100% endpoint was used to normalize itself. `max_abs_dev` now uses only the independently evaluated 10%, 50%, and 90% points. The procedure explicitly requires a separate run for each channel pair (A/B, A/C, A/D); the 100% endpoint remains a normalization point, not an independent accuracy observation.
2. **T05 gravimetric injection volume** — retained `((w1 - w2) * 1000) / water_density`. This is the physically correct sign for this procedure: the autosampler withdraws liquid from the vial, so post-injection vial mass (`W2`) is lower than pre-injection mass (`W1`). Added explicit procedure text and input validation to reject mass gain, non-positive density/volume, and non-positive injection count. The previous preliminary audit's claim that this sign was reversed was incorrect; this remediation corrects that earlier interpretation rather than changing a correct formula.
3. **T08 temperature chart** — chart now reads the actual raw arrays and plots setpoint, instrument display, and corrected reference at every setpoint instead of treating arrays as scalar outputs.
4. **T09/T14/T15 charts** — removed synthetic caffeine/Gaussian spectrum reconstruction. T09 uses a metric chart for the three measured landmarks and lamp metrics. T14/T15 now plot the six measured wavelength replicates against the CRM reference. A true spectrum chart only renders when paired raw wavelength/absorbance arrays are present.
5. **T18 stray light** — added explicit method selector A/B. Procedure A requires `delta_a` and evaluates `delta_a` plus derived `stray_light_s`; Procedure B requires `a_max` and evaluates only `a_max`. The unused alternative method's input and limits no longer block or influence the result.
6. **Input validation** — Python and TypeScript now reject non-finite numbers, invalid select options, series with a reading count other than the specified exact length, invalid numeric domains, non-positive physical denominators/widths, invalid T05 mass direction, non-monotonic T06 volumes/T10 concentrations, invalid CRM wavelength/absorbance ranges, invalid T18 method selection, and invalid T19/T20 denominators. Calculation failures force `INCOMPLETE`, never `PASS`.
7. **T02 procedure alignment** — clarified that each entered flow-rate replicate is calculated from the collected volume and elapsed time using `Q = V × 60 / t`, and that raw elapsed times/collection evidence must be retained with the run. The existing specialized flow-rate API and field contract remain unchanged.
8. **T11 baseline trace** — added an optional 30-point raw baseline trace for visual traceability. The reported Noise/Drift remain values from the validated instrument analysis; the application does not infer those values from the optional trace.
9. **Procedure clarity** — T03 now defines peak-to-peak over a fixed 5-minute window; T08 requires four setpoints (25, 40, 50, 60 °C); T20 explicitly documents that this model calculates N for the second designated peak and that suitability limits are method-specific.
10. **Protocol version** — bumped to 2.1.1. TypeScript protocol and `docs/protocol.md` regenerated from the Python blueprint.

## Reference tests added

- T04 zero normalization span rejected; endpoint is not scored as a tautological deviation.
- T05 known gravimetric vector returns approximately 500.7 µL; mass gain is rejected.
- T18 A and B are tested independently.
- Exact replicate count and strict select enums are tested.
- T19 zero denominator is rejected.
- Full 20-test reference fixture must execute every declared formula and produce PASS on the controlled dataset.
- TypeScript parity tests cover strict enums and T18 A/B method branching.

## Verification status in this execution environment

- Python source compilation: PASS (`compileall`).
- Protocol TypeScript regeneration: PASS; generated file is current (`--check`).
- Direct backend calculation harness: PASS; controlled fixture scored 20/20 PASS; T18 A and B branch tests PASS; T05 reference vector approximately 500.7021 µL and PASS.
- Full pytest suite: BLOCKED before collection because `asyncpg` is not installed in this environment and network access prevents installing it.
- Frontend Vitest/build: NOT RUN because `node_modules` is absent and package installation is unavailable in this environment.

## Scientific items still requiring controlled reference confirmation

This patch does not validate the scientific provenance of acceptance limits against licensed/current USP and Shimadzu source editions. QA must confirm edition, chapter/table/page, applicability to the LC-2050C configuration, and approval status. In particular, T04 GPV method/solvent details, T03 pulsation definition, T11 baseline noise/drift calculation, T18 procedure-specific source requirements, and T20 method-specific system suitability limits remain subject to qualified scientific review.
