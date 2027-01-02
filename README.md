# BPS-modular

ESA Biomass Processing Suite (BPS 4.4.2, 4.4.3, 4.4.4, 4.4.5, 4.5.0) as ESA MAAP Processing (Intellect)
services, one per processing level. L2B is not done yet.

| Folder | What is in it |
|---|---|
| [`l1/`](l1/README.md) | L1 service, Level 0 to L1A and L1B: image, code, tests, Intellect files, user guide |
| [`l1c/`](l1c/README.md) | L1C service, L1A to L1C stack: the same for stacking |
| [`l2a/`](l2a/README.md) | L2A service, L1C to L2A: the same for L2A |
| [`cli/`](cli/README.md) | commands that start these services' jobs from a terminal of ESA MAAP Coding |
| `common/` | what all services use: MAAP login, download, BPS fixes, lockfiles, and their tests |

## Releases

Each service has its own image, published by a tag on `main`:

| Tag | Image |
|---|---|
| `2027.01.1` | `ghcr.io/joseph2207/bps-modular` (L1) |
| `l1c-2027.01.1` | `ghcr.io/joseph2207/bps-modular-l1c` (L1C) |
| `l2a-2027.01.1` | `ghcr.io/joseph2207/bps-modular-l2a` (L2A) |

A change in `common/` reaches a published image only when that service is tagged again.

## Code

The processor installation and MAAP access come from
[BPS-L0-to-L2B](https://github.com/joseph2207/BPS-L0-to-L2B); `common/bpscommon/bpsfixes.py` (ESA's fixes from BPS
4.5.0, applied to 4.4.x when an image is built) is its file, unchanged. `scripts/lock.py` there regenerates the
lockfiles when ESA releases a new BPS version.

Images build from the repository root: `docker build -f l1/Dockerfile .` (or `l1c/Dockerfile`, `l2a/Dockerfile`).

Tests (no BPS and no MAAP account needed), one service at a time:

```
pip install requests pytest
python -m pytest l1/tests common/tests
python -m pytest l1c/tests common/tests
python -m pytest l2a/tests common/tests
python -m pytest cli/tests
```
