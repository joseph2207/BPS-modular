# BPS-modular

ESA Biomass Processing Suite (BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5, 4.5.0) as ESA MAAP Processing (Intellect)
services, one per processing level. So far: **L1** (Level 0 to L1A and L1B), described here, and **L1C** (L1A to L1C
stack), a separate image and code described in [`l1c/README.md`](l1c/README.md). L2A and L2B are not done yet.

## What the L1 job does

You select one Level 0 product (`S1/S2/S3_RAW__0S`) from the catalogue; Intellect downloads it before the job
starts. The job finds its RAW_0M, AUX_ORB, AUX_ATT, AUX_TEC, AUX_INS and AUX_PP1 in the MAAP catalogue, lists
the products it selected, downloads them, runs BPS framing, and runs the L1 processor on every frame, or only on
the frames you ask for.

The baseline and global coverage are those of the RAW_0S product. AUX_INS and AUX_PP1 of the same baseline are
preferred; if the chosen BPS version can read none of them, the next best file is used and the log says so.

## Set up the service

In ESA MAAP Processing: *Integrate your own algorithm*, *Processing services*, new *Processor* (empty).

1. **Descriptor**, required resources: Memory 32 GB (the job stops below 20 GB), Storage 50 GB, 8 CPU. Storage
   and CPU are starting values, not measured.
2. **Sources**: paste [`services/l1/Dockerfile`](services/l1/Dockerfile) and
   [`services/l1/workflow.sh`](services/l1/workflow.sh) (tick *Executable*).
3. **Input definitions**. The first three are required. Remove any other input.

   | ID | Type | What to enter |
   |---|---|---|
   | `RAW_0S` | **Catalogue product** | one Level 0 product `S1/S2/S3_RAW__0S` |
   | `BPS_version` | string | 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0 |
   | `Token` | string | your MAAP offline token (portal.maap.eo.esa.int, valid 90 days) |
   | `Frames` | string, not required | frames to process, such as `056,057`, `056-058` or `056-058,060`; blank: all |
   | `desired_output` | enum, several choices, not required | `SCS_1S`, `DGM_1S`, `SCS_1M`; none selected: all |
4. **Output definitions**, format *Any other format*: `products` and `report`.
5. **Build**.

The job's work folder must hold the BPS resource folders, which are not catalogue products:
`/home/worker/workDir/dem` (with `dem/<copernicus or srtm>/<version>`), `gmf` and `iri`.

## What you get

Always two zips:

- `products/BPS_L1_products_<acquisition start>_<stop>.zip`: one folder per product of the types selected in
  `desired_output`: SCS__1S (L1A standard), SCS__1M (L1A monitoring) and DGM__1S (L1B), for every processed frame. If there is none, it holds `NO_PRODUCTS.txt` with the reason.
- `report/BPS_L1_report_<SUCCESS, PARTIAL or FAILED>_<run time>.zip`: `run_report.json` (inputs used, one line per
  frame, warnings, AUX files that were skipped), `run.log`, the BPS logs and the JobOrders.

The frame numbers of a product are known only after BPS framing. The log and `run_report.json` list them; a frame
that is not in the product fails the job before L1 processing, with the list in the message.

BPS needs both SCS outputs in every run, so they are computed even when not selected. DGM__1S is not computed
unless selected.

**Intellect shows every job as successful, also a failed one**, because it saves the outputs only then. The name
of the report zip says how the job went. Nothing is saved if the platform stops the container (memory or time
limit, cancel).

## Publish the image (maintainer)

The service's Dockerfile starts from `ghcr.io/joseph2207/bps-modular`. After merging, push a tag such as
`2026.12.1`: CI builds, tests and publishes the image. After the first one, make the package public (GitHub,
Packages, `bps-modular`, Package settings, Change visibility).

## Code

`bpsrun/` and `locks/` come from [BPS-L0-to-L2B](https://github.com/joseph2207/BPS-L0-to-L2B), cut down to what
L1 needs; `bpsrun/bpsfixes.py` (ESA's fixes from BPS 4.5.0, applied to 4.4.x when the image is built) is its
file, unchanged. `scripts/lock.py` there regenerates the lockfiles when ESA releases a new BPS version.

Tests (no BPS and no MAAP account needed): `pip install requests pytest && python -m pytest tests`.
