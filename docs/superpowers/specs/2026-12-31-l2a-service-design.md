# L2A service: design

2026-12-31. Status: approved by the owner.

## What and why

A third ESA MAAP Processing (Intellect) service: L1C (`STA__1S`) to L2A, with BPS 4.4.2 to 4.5.0, separate from
L1 and L1C so each can change on its own. Not in scope: L2B, previous-cycle FD, any change to L1 or L1C.

## Approaches

1. Move the code that L1C and L2A share (catalogue, preflight) to `common/`. Less code; changes a service that works.
2. **`l2a/` with its own job code, reusing `common/` as it is (chosen).** L1 and L1C are not touched.

## Service form

Inputs: `SX_STA__1S` (catalogue product, one `S1/S2/S3_STA__1S`), `BPS_version`, `Token`.
Outputs: `products` and `report`. Exit code 0 always, as in L1 and L1C.

## Which L1C are processed

- From `BiomassLevel1c` and `BiomassLevel1cIOC` (what ESA's `get_stack` searches), with the selected product's swath,
  phase, global coverage, major cycle, track, frame and baseline.
- One per repeat cycle; the highest last 6 characters wins. The selected product is always used.
- Drift (CDR) products are not used.
- At least 2 (owner), at most the 7 repeat cycles. Interferometric stacks have 3.
- All must name the same primary image, read where BPS reads it. If not, the job fails and says which (owner).

## The job

1. Check inputs, memory (20 GB, BPS-L0-to-L2B's minimum), the FNF folder and the token.
2. Search the catalogue; stop if fewer than 2 products.
3. Choose an `AUX_PP2_2A` the BPS version can read: same baseline first, then valid on the dates, then newest.
4. Unpack the selected L1C, download the others, comparing primary images as they arrive.
5. Run `bps_l2a_processor` without a previous FD (owner), asking for FH, GN and FD.
6. Success needs FH and GN, and FD for interferometric stacks. What BPS did write is kept in the zip either way.

## Checks

Tests with a stand-in processor; in CI, inside the image, all five versions: processor tag, JobOrder parser,
`AUX_PP2_2A` and FNF readers, primary image read as BPS reads it, and a start-up run laid out as Intellect does.
Not possible from a cloud thread: a BPS run on real data.
