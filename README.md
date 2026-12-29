# BPS-modular

ESA Biomass Processing Suite (BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5, 4.5.0) as ESA MAAP Processing (Intellect)
services, one per processing level. So far: **L1** (Level 0 to L1A and L1B). L1C, L2A and L2B are not done yet.

## What the L1 job does

You give one Level 0 product (`S1/S2/S3_RAW__0S`). The job finds its RAW_0M, AUX_ORB, AUX_ATT, AUX_TEC,
AUX_INS and AUX_PP1 in the MAAP catalogue, downloads them, runs BPS framing, and runs the L1 processor on every
frame of that product.

## Set up the service

In ESA MAAP Processing: *Integrate your own algorithm*, *Processing services*, new *Processor* (empty).

1. **Descriptor**, required resources: Memory 32 GB (the job stops below 20 GB), Storage 50 GB, 8 CPU. Storage
   and CPU are starting values, not measured.
2. **Sources**: paste [`services/l1/Dockerfile`](services/l1/Dockerfile) and
   [`services/l1/workflow.sh`](services/l1/workflow.sh) (tick *Executable*).
3. **Input definitions**: all required, all literal **strings**.

   | ID | What to enter | Example |
   |---|---|---|
   | `RAW_0S` | ID of the Level 0 product | `BIO_S1_RAW__0S_20261216T004802_20261216T004918_T_G01_M06_C07_T001_F013_01_E2IC78` |
   | `BPS_version` | 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0 | `4.5.0` |
   | `Token` | your MAAP offline token (portal.maap.eo.esa.int, valid 90 days) | |
   | `Mission_phase` | `TOMOGRAPHIC` or `INTERFEROMETRIC` | `TOMOGRAPHIC` |
   | `Global_coverage_id` | global coverage number | `1` |
   | `Baseline` | baseline of the L1 products; AUX_INS and AUX_PP1 of this baseline are preferred | `02` |

   `Mission_phase` and `Global_coverage_id` must match the `RAW_0S` name, or the job stops.
4. **Output definitions**, format *Any other format*: `products` and `report`.
5. **Build**.

The job's work folder must hold the BPS resource folders, which are not catalogue products:
`/home/worker/workDir/dem` (with `dem/<copernicus or srtm>/<version>`), `gmf` and `iri`.

## What you get

- `products`: one zip per product, SCS__1S and SCS__1M (L1A) and DGM__1S (L1B), for every frame.
- `report`: one zip with `run_report.json` (inputs used, one line per frame, warnings), `run.log`, the BPS logs
  and the JobOrders.

The job succeeds when at least one frame was processed; `run_report.json` then says `partial` if another frame
failed. It fails when no frame was processed, and the reason is in the job's log.

## Publish the image (maintainer)

The service's Dockerfile starts from `ghcr.io/joseph2207/bps-modular`. After merging, push a tag such as
`2026.12.1`: CI builds, tests and publishes the image. After the first one, make the package public (GitHub,
Packages, `bps-modular`, Package settings, Change visibility).

## Code

`bpsrun/` and `locks/` come from [BPS-L0-to-L2B](https://github.com/joseph2207/BPS-L0-to-L2B), cut down to what
L1 needs; `bpsrun/bpsfixes.py` (ESA's fixes from BPS 4.5.0, applied to 4.4.x when the image is built) is its
file, unchanged. `scripts/lock.py` there regenerates the lockfiles when ESA releases a new BPS version.

Tests (no BPS and no MAAP account needed): `pip install requests pytest && python -m pytest tests`.
