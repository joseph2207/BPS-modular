# L1C (Stack) service: design

2026-12-30. Status: approved by the owner; built in PR #6.

## What and why

A second ESA MAAP Processing (Intellect) service that stacks L1A (`SCS__1S`) into L1C (`STA__1S`, `STA__1M`),
usable by non-experts, with BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0. It is separate from L1, so each can change on
its own.

Not in scope: starting from L0, choosing output types or the primary image, any change to the L1 service.

## Approaches

1. One image, each service pinning its own tag. Least code, one build; shared code couples the two.
2. Separate images, shared code. Independent releases; a code change still reaches both.
3. **Separate images and separate copies of the code (owner's choice).** Full independence; a fix needed in both
   must be made twice.

## Layout

- `l1c/`: everything the image is built from (`Dockerfile`, `bpsrun/`, `locks/`, `tests/`).
- `services/l1c/`: `Dockerfile` and `workflow.sh`, pasted into Intellect.
- `.github/workflows/image-l1c.yml`: publishes `ghcr.io/joseph2207/bps-modular-l1c` on tags `l1c-YYYY.MM.N`.
- L1 code, locks, tests and workflow are not changed. Only `README.md` and `CLAUDE.md` are.
- `l1c/bpsrun` starts from this repo's L1 code plus the stack parts of BPS-L0-to-L2B (JobOrder, AUX_PPS and FNF
  readers, memory formula). `bpsfixes.py` and the locks are copied unchanged.

## Service form

| Input | Type |
|---|---|
| `SX_SCS` | Catalogue product: one `S1/S2/S3_SCS__1S` |
| `BPS_version` | string |
| `Token` | string |

Outputs: `products` and `report`. Descriptor: 64 GB memory, 100 GB storage (not measured), 8 CPU.

## Which L1A are stacked

- The selected product is always used, even if the catalogue has a newer version of it.
- The others come from `BiomassLevel1a` with the same swath, global coverage, mission phase, major cycle, track,
  frame and baseline.
- One per repeat cycle (C01 to C07). If a cycle has several, the highest last 6 characters wins.
- Drift (CDR) products are not used. A selected drift product, or one without a frame number, is refused.
- Fewer than 3 in total, counting the selected one: the job fails and lists what it found.
- A major cycle still being acquired is stacked with what exists, if that is at least 3.

## The job

1. Check the inputs, the token and the FNF folder `/home/worker/workDir/fnf`.
2. Search the catalogue.
3. Choose an AUX_PPS that the BPS version can read: same baseline first, then valid on the dates, then newest.
4. Work out the memory the stack processor needs for this number of dates (BPS's formula); stop if there is less.
5. Download the other L1A. A failed download fails the job: a smaller stack is made only when the catalogue lacks a
   cycle.
6. Run the stack processor. Success needs one `STA__1S` per date, one `STA__1M` and a stack made with the FNF mask.
7. Save `products/BPS_L1C_products_<start>_<stop>.zip` and
   `report/BPS_L1C_report_<SUCCESS or FAILED>_<run time>.zip`. Exit code 0 always, as in L1.

## Checks

- Tests with a stand-in stack processor and sample catalogue responses.
- CI, inside the built image, for all five versions: processor tag, JobOrder parser, AUX_PPS and FNF readers,
  memory formula, and a start-up run laid out as Intellect lays it out.
- Not possible from here: a BPS run on real data, and the live catalogue search (`catalog.maap.eo.esa.int` is not
  reachable).

## Left to the builder

File names inside `l1c/`, message wording, test layout.
