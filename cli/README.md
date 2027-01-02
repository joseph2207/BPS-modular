# BPS CLI: start the jobs from MAAP Coding

Three commands that start a job of the [L1](../l1/README.md), [L1C](../l1c/README.md) or [L2A](../l2a/README.md)
service from a terminal of ESA MAAP Coding. The job is the same as one started in Processing.

## Install

```
pip install "https://github.com/joseph2207/BPS-modular/archive/refs/heads/main.tar.gz#subdirectory=cli"
```

To update, add `--force-reinstall --no-deps`. If a command is then "not found", add `~/.local/bin` to `PATH`.

## Your token

Pass `$MAAP_CATALOGUE_ACCESS_TOKEN`, which MAAP Coding sets for you. It lasts 12 hours, and a job needs it until it
has downloaded its inputs, so a job that waits in the queue longer than that fails. Your MAAP offline token
(portal.maap.eo.esa.int, 90 days) works too. `$MAAP_CATALOGUE_REFRESH_TOKEN` does not: the services cannot use it.

Processing's API key is read from `INSULA_APIAUTH_TOKEN`, which ESA's own CLI uses too.

## Use

```
bps_l1_modular  BIO_S3_RAW__0S_20261111T235652_20261111T235845_T_G01_M05_C06_T030_F004_01_E0RD55 4.4.4 $MAAP_CATALOGUE_ACCESS_TOKEN SCS_1S
bps_l1c         BIO_S1_SCS__1S_20260503T010257_20260503T010317_T_G01_M03_C04_T016_F049_02_DQTY71 4.4.4 $MAAP_CATALOGUE_ACCESS_TOKEN
bps_l2a_modular BIO_S1_STA__1S_20260426T231610_20260426T231630_T_G01_M03_C02_T015_F022_02_DS6ZVP 4.4.4 $MAAP_CATALOGUE_ACCESS_TOKEN
```

- BPS version: 4.4.2, 4.4.3, 4.4.4, 4.4.5 or 4.5.0.
- `bps_l1_modular` only: after the token, any of `SCS_1S`, `DGM_1S`, `SCS_1M` (none: all), and
  `--frames 056-058,060` (none: all).
- `-h` shows the help.

The command prints the link to the job in Processing's Monitor. The outputs go to your default output folder.
Processing shows a failed job as successful too: the name of the report zip says how it went. Your token is stored
in the job's inputs, as when you start the job in Processing.

The names end in `_modular` where ESA's CLI in Coding already has `bps_l1` and `bps_l2a`.

The services are called by their Processing IDs (207, 209, 210), set in `bps_modular_cli.py`.
