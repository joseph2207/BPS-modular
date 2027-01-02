# Project memory

Goal: one ESA MAAP Processing (Intellect) Docker service per BPS level (L1, L1C, L2A, L2B), each with every BPS
version 4.4.2 to 4.5.0, usable by non-experts. L1 and L1C work on MAAP (owner, 2026-12-31). L2A is built, not yet run on real data. Input retrieval and processor installation
follow https://github.com/joseph2207/BPS-L0-to-L2B (not its overall design).

## How to work
- Use the Ponytail plugin to plan and write code. Answer concisely. Ask when a choice is the owner's.
- If access, a domain, a document or a token is missing, say exactly what and stop. No guessing or mocking.
- Before "done": run the tests and paste the summary line, CI green on the PR, Ponytail review of the diff
  (fix what affects correctness, list the rest in the PR), and say what was not verified.
- Save the owner's corrections here.

## Decisions
- RAW_0S is a catalogue input. Intellect puts it in `inDir/<input ID>/<product ID>.ZIP` (seen with a probe job).
- Baseline and global coverage come from the RAW_0S name. AUX_INS/AUX_PP1 of the same baseline are preferred.
  ORB, ATT and TEC are matched on it too. No Mission_phase input:
  the phase is in the RAW_0S name too.
- Every job ends with exit code 0, because Intellect saves outputs only then. Exactly one zip in `products` and one
  in `report`; the report's name has the status.
- The job log names the selected products, not the AUX files that were passed over.
- `Frames` (optional): lists and ranges; blank is all; a frame not in the product fails the job and lists them.
- `desired_output` (optional enum, several): SCS_1S, DGM_1S, SCS_1M; none is all. BPS requires both SCS outputs, so
  only DGM__1S is left out of the JobOrder when not selected.
- Intellect writes several enum choices as `ID="a,b"` and a blank optional input as `ID=` (seen with a probe job).
- Layout (owner): `l1/`, `l1c/` and `l2a/` hold everything that is that service's alone; files identical for the services are
  in `common/` (`bpscommon`, locks, their tests). This replaces the earlier "separate copies" choice. Still separate
  images and releases: a change in `common/` reaches a published image only when that service is tagged.
- L1C (owner): always stack the L1A the user selected, even if a newer version exists. For the other repeat cycles
  the highest last 6 characters wins.
- L1C inputs: `SX_SCS`, `BPS_version`, `Token`. 3 to 7 L1A. The FNF mask is in `/home/worker/workDir/fnf`.
- MAAP catalogue (seen 2026-12-30): L1A items carry no `file:size`; filtering on `product:type`,
  `eofeos:global_coverage_id`, `eofeos:major_cycle_id`, `track` and `frame` works.
- L2A (owner): inputs `SX_STA__1S`, `BPS_version`, `Token`. 2 to 7 L1C. No previous-cycle FD input. All L1C must name
  the same primary image, or the job fails and says which. The selected L1C is always used, as in L1C.
- MAAP catalogue (seen 2027-01-01): `STA__1S` is in `BiomassLevel1c` (none in `BiomassLevel1cIOC` for the stack tried); the
  same filter as for L1A works; items carry no `file:size` but have `eofeos:stack_id` and
  `eofeos:is_coregistration_primary`. Track 15, G01 M03: 82 stacks, each with one stack id and one primary.
- CLI (`cli/`, runs in MAAP Coding): `bps_l1_modular`, `bps_l1c`, `bps_l2a_modular` <product ID> <BPS version>
  <token>; L1 also takes outputs and `--frames`. Outputs go to the default folder. Services in Processing:
  207 L1, 209 L1C, 210 L2A. API key from `INSULA_APIAUTH_TOKEN`, header `Authorization: apikey ...`.
- A job's catalogue input is the STAC item's `assets.product.href` (identical to what past jobs show, seen
  2027-01-02). A search by `ids` needs `collections`, or finds nothing.
- The services and the CLI take `$MAAP_CATALOGUE_ACCESS_TOKEN` of Coding (typ Bearer, 12 h, used as it is) or the
  offline token (exchanged). `$MAAP_CATALOGUE_REFRESH_TOKEN` (client pal-impersonate-client) can't be exchanged.

## Corrections
- A CLI command must run directly, with no setup step: use the token MAAP Coding already sets.
- Never reuse a command name of ESA's CLI in Coding (`bps_l1`, `bps_stack`, `bps_l2a`): end it in `_modular`.
- Web access: ask for the exact page needed (e.g.
  https://cgi-italy.github.io/insula/docs/components/intellect/develop.html), not the whole domain.

## Gotcha
- `common/bpscommon/bpsfixes.py` is part of the processor installation: every level needs it. BPS 4.4.x fails in L1 framing
  without it (`set_from_utc_string`). Before dropping anything from BPS-L0-to-L2B, read what it fixes.
- From a chat sandbox the MAAP catalogue does not resolve; a temporary CI branch can query it.
- This repository uses SHA-256 object IDs: a fresh clone may need `git init --object-format=sha256`.
