# Evidence manifest — corrective change to the certificate charts

Application 2.5.4 · Protocol 2.1.1 · branch commit `b00eef0`
Generated on the working copy at /home/user/working. No deployment, no push.

Every figure here was produced by a script in this folder against the file it names;
no PDF is a hand-drawn illustration of what the change is supposed to do.

## Contents

### .

| file | bytes | sha256 (first 16) |
|---|---|---|
| `render_before_after.py` | 7484 | `ac9379812197f3aa` |
| `render_real_row.py` | 2883 | `d6e8871f978484bc` |
| `rendered-values.json` | 16867 | `6b019665e7383e37` |
| `verify_against_real_row.py` | 4867 | `f85cbcdf30e0c9e1` |

### before-source

| file | bytes | sha256 (first 16) |
|---|---|---|
| `test_certificate_charts_254_shipped.py` | 21709 | `016fbe2b3f85e1d7` |

### logs

| file | bytes | sha256 (first 16) |
|---|---|---|
| `A1-backend-pytest-full.log` | 602 | `011645c3b03e5f16` |
| `A2-t04-t08-t07-verbose.log` | 4310 | `86209673fa39f152` |
| `A3-guard-proof.log` | 3264 | `f0785346d578cf46` |
| `A4-frontend-vitest.log` | 734 | `36c105e6b8a6b580` |
| `A5-production-build.log` | 1466 | `e359a5783939efb7` |
| `A6-real-row-verification.log` | 1191 | `d9dc65fd169355e0` |

### pdf

| file | bytes | sha256 (first 16) |
|---|---|---|
| `T04-gap-dev90.after-corrective.pdf` | 44669 | `023126fee7fa697f` |
| `T04-gap-dev90.before-2.5.4.pdf` | 44804 | `4a396296598e1498` |
| `T07-single.after-corrective.pdf` | 44558 | `3b0b01b33e1e74ad` |
| `T07-single.before-2.5.4.pdf` | 44562 | `a990025f0a91d2c0` |
| `T08-incomplete.after-corrective.pdf` | 45497 | `f1e6f66e9cc956d6` |
| `T08-incomplete.before-2.5.4.pdf` | 45354 | `a3ccdb5ace1d210a` |
| `T08-no-offset.after-corrective.pdf` | 44782 | `ac870f44a786acc7` |
| `T08-no-offset.before-2.5.4.pdf` | 45257 | `56c81a0d02c0ee98` |
| `T08-real-row.after-corrective.pdf` | 45389 | `32fb5e33dac7d208` |
| `T08-real-row.before-2.5.4.pdf` | 45302 | `9c26a23bfc31f0dd` |
| `T08-split-limits.after-corrective.pdf` | 45481 | `3387ff3a3c560be4` |
| `T08-split-limits.before-2.5.4.pdf` | 45374 | `297ca92585a8546d` |

## What each script does

- `render_before_after.py` — loads the shipped 2.5.4 module (saved byte-for-byte in
  `before-source/`, md5 `5f0a8059c9bd9f88d63bfe886ac07ac2`) beside the corrected one,
  renders the five scenarios through the certificate's own `chart_pages` wrapper, and
  writes every plotted value to `rendered-values.json`.
- `render_real_row.py` — the same two modules, fed a real `calibration_test_results`
  T08 row from the seeded end-to-end database rather than a fixture.
- `verify_against_real_row.py` — asserts the plotted maxima equal the `error_set` and
  `error_display` the engine stored, and recovers the corrected reference from the
  figure to compare it with `t_ref_corrected` in the database.

## Logs

| log | what it shows |
|---|---|
| `A1-backend-pytest-full.log` | full backend suite on the committed tree |
| `A2-t04-t08-t07-verbose.log` | the 40 targeted tests, named |
| `A3-guard-proof.log` | the same tests against the shipped code (23 fail) and the corrected code (40 pass) |
| `A4-frontend-vitest.log` | 75/75, the change does not touch the frontend |
| `A5-production-build.log` | 17/17 pages |
| `A6-real-row-verification.log` | figure vs engine, on real stored data |
