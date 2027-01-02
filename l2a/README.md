# BPS L2A: L1C to L2A

An ESA MAAP Processing (Intellect) service, separate from L1 and L1C, with BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0.

## What the job does

You select one Level 1C product (`S1/S2/S3_STA__1S`) from the catalogue; Intellect downloads it before the job
starts. The job looks for the other repeat cycles of the same frame in the MAAP catalogue: same swath, mission
phase, global coverage, major cycle, track, frame and baseline. It takes one product per cycle, the newest by the
last 6 characters, and always the one you selected for its own cycle. Drift (CDR) products are not used.
**At least 2 products are needed**; 7 is a full tomographic stack, and an interferometric one has 3.

All the products must have been coregistered to the same primary image. If one was not, **the job fails** and
names both images.

It then picks the AUX_PP2_2A file (same baseline first, then valid on the dates, then newest, readable by the chosen
BPS version), downloads the other L1C products and runs the BPS L2A processor. No forest disturbance product of an
earlier coverage is used, so BPS treats every stack as the first one. A download that fails fails the job.

## Set up the service

In ESA MAAP Processing: *Integrate your own algorithm*, *Processing services*, new *Processor* (empty).

1. **Descriptor**, required resources: Memory 64 GB, Storage 100 GB, 8 CPU. None is measured; the job refuses to
   run with less than 20 GB of memory.
2. **Sources**: paste [`l2a/intellect/Dockerfile`](intellect/Dockerfile) and
   [`l2a/intellect/workflow.sh`](intellect/workflow.sh) (tick *Executable*).
3. **Input definitions**, all required. Remove any other input.

   | ID | Type | What to enter |
   |---|---|---|
   | `SX_STA__1S` | **Catalogue product** | one Level 1C product `S1/S2/S3_STA__1S` |
   | `BPS_version` | string | 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0 |
   | `Token` | string | your MAAP offline token (portal.maap.eo.esa.int, valid 90 days), or `$MAAP_CATALOGUE_ACCESS_TOKEN` of MAAP Coding (12 hours) |
4. **Output definitions**, format *Any other format*: `products` and `report`.
5. **Build**.

The job's work folder must hold `/home/worker/workDir/fnf` (the Forest/Non-Forest mask), which is not a catalogue
product.

## What you get

Always two zips:

- `products/BPS_L2A_products_<first start>_<last stop>.zip`: the `FP_FH__L2A` (forest height), `FP_GN__L2A` (ground
  cancellation) and `FP_FD__L2A` (forest disturbance) folders that BPS wrote. A job succeeds only with FH and GN,
  and also FD for an interferometric stack. A job that fails because one is missing still keeps the others in the zip.
  If BPS wrote none, the zip holds `NO_PRODUCTS.txt` with the reason.
- `report/BPS_L2A_report_<SUCCESS or FAILED>_<run time>.zip`: `run_report.json` (inputs used, warnings, AUX files
  that were skipped), `run.log`, the BPS log and the JobOrder.

**Intellect shows every job as successful, also a failed one**, because it saves the outputs only then. The name
of the report zip says how the job went. Nothing is saved if the platform stops the container.

## Publish the image (maintainer)

The service's Dockerfile starts from `ghcr.io/joseph2207/bps-modular-l2a`. After merging, push a tag such as
`l2a-2027.01.1`: CI builds, tests and publishes the image. After the first one, make the package public (GitHub,
Packages, `bps-modular-l2a`, Package settings, Change visibility).

## Code

This folder holds everything that is L2A's alone; login, download, BPS fixes and lockfiles are in [`../common`](../common).
The JobOrder comes from [BPS-L0-to-L2B](https://github.com/joseph2207/BPS-L0-to-L2B). See the [main README](../README.md)
for the tests.
