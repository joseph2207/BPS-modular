# BPS L1C (Stack): L1A to L1C

An ESA MAAP Processing (Intellect) service, separate from L1, with BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0.

## What the job does

You select one Level 1A product (`S1/S2/S3_SCS__1S`) from the catalogue; Intellect downloads it before the job
starts. The job looks for the other repeat cycles of the same stack in the MAAP catalogue: same swath, global
coverage, mission phase, major cycle, track, frame and baseline. It takes one product per cycle (C01 to C07), the
newest by the last 6 characters, and always the one you selected for its own cycle. Drift (CDR) products are not
used. **With fewer than 3 products in total the job fails** and lists the cycles it found.

It then picks the AUX_PPS file (same baseline first, then valid on the dates, then newest, readable by the chosen
BPS version), checks memory and storage, downloads the other L1A products and runs the BPS stack processor.
A download that fails fails the job: it never makes a smaller stack than the catalogue allows.

## Set up the service

In ESA MAAP Processing: *Integrate your own algorithm*, *Processing services*, new *Processor* (empty).

1. **Descriptor**, required resources: Memory 64 GB, Storage 100 GB, 8 CPU. Storage and CPU are not measured.
   BPS's own formula asks for about 26 GB of memory for 3 products, 41 GB for 6 and 49 GB for 7.
2. **Sources**: paste [`services/l1c/Dockerfile`](../services/l1c/Dockerfile) and
   [`services/l1c/workflow.sh`](../services/l1c/workflow.sh) (tick *Executable*).
3. **Input definitions**, all required. Remove any other input.

   | ID | Type | What to enter |
   |---|---|---|
   | `SX_SCS` | **Catalogue product** | one Level 1A product `S1/S2/S3_SCS__1S` |
   | `BPS_version` | string | 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0 |
   | `Token` | string | your MAAP offline token (portal.maap.eo.esa.int, valid 90 days) |
4. **Output definitions**, format *Any other format*: `products` and `report`.
5. **Build**.

The job's work folder must hold `/home/worker/workDir/fnf` (the Forest/Non-Forest mask), which is not a catalogue
product.

## What you get

Always two zips:

- `products/BPS_L1C_products_<first start>_<last stop>.zip`: one `STA__1S` folder per date and one `STA__1M`. If the
  job failed, it holds `NO_PRODUCTS.txt` with the reason.
- `report/BPS_L1C_report_<SUCCESS or FAILED>_<run time>.zip`: `run_report.json` (inputs used, warnings, AUX files
  that were skipped), `run.log`, the BPS log and the JobOrder.

**Intellect shows every job as successful, also a failed one**, because it saves the outputs only then. The name
of the report zip says how the job went. Nothing is saved if the platform stops the container.

## Publish the image (maintainer)

The service's Dockerfile starts from `ghcr.io/joseph2207/bps-modular-l1c`. After merging, push a tag such as
`l1c-2027.01.1`: CI builds, tests and publishes the image. After the first one, make the package public (GitHub,
Packages, `bps-modular-l1c`, Package settings, Change visibility).

## Code

This folder is its own copy, so L1 and L1C can change separately: **a fix that both need is made twice** (start with
`diff -r ../bpsrun bpsrun`). The stacking parts come from
[BPS-L0-to-L2B](https://github.com/joseph2207/BPS-L0-to-L2B). `locks/` and `bpsrun/bpsfixes.py` are copies.

Tests (no BPS and no MAAP account needed), from this folder: `pip install requests pytest && python -m pytest tests`.
