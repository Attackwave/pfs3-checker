# pfs3-checker

A test kit for PFS3 filesystem handlers on AmigaOS (pfs3aio and its
variants). The handler runs under a real Kickstart in an emulator; the
kit sends it DOS packets and shell commands, damages volumes, measures
speed, and reads the resulting disk images on the host with a checker
that shares no code with any handler. One script runs everything and
writes a report.

```sh
./pfs3-checker.py --check-requirements     # what is installed, what is missing
./pfs3-checker.py --check-all              # every check (about 100 minutes)
./pfs3-checker.py --check-packets --check-perf
./pfs3-checker.py --check-tools --package packages/NAME --handler pfs3aio-largefile
./pfs3-checker.py --create-report output/RUN   # the report again, with the review
```

## With an assistant

`OPERATING.md` is the whole procedure for an assistant that can run commands
(a coding agent in a terminal): requirements, the run, the review of
every finding against the raw logs, the report. Clone the repository, put
your ROM, Workbench disk and package into `roms/`, `workbench/` and
`packages/`, open the assistant in this directory and say:

    Do what OPERATING.md says.

Everything it does goes through `pfs3-checker.py`, so the same run works
without it; its part of the report is section 3 and is marked as a
reviewer's reading.

## The checks

| Option | Covers | About |
|--------|--------|-------|
| `--check-packets` | Every DOS packet the handler answers, sent directly, in nine chapters: volume identity, locks and paths, file I/O, directories, metadata, links, record locks and notification, a full volume, volume control. About 800 single checks, each against the AmigaDOS specification. | 2 min |
| `--check-perf` | Sequential write and read, seeks, many small files, listing, delete: seconds per phase. | 1 min |
| `--check-tools` | `pfsformat` with 512 to 4096 byte blocks; the options of `pfsformat`, `setfnsize`, `setdeldir`, `setlargefile`, `pfsupdate`, `pfsdoctor INFO`. | 6 min |
| `--check-ops` | Everyday shell operations: comments, long names, protection, rename, links, deep trees, many files, `.DELDIR`, a full disk. | 15 min |
| `--check-clean` | Every file of a filled volume read, files written and deleted, `pfsdoctor CHECK` before and after. | 4 min |
| `--check-update` | `pfsupdate` into the RDB and back, over four boots. | 3 min |
| `--check-corpus` | 27 volumes with one structure damaged each: what the handler reads, what `pfsdoctor REPAIR` saves. | 45 min |
| `--check-big` | Volumes of 6 GB and 110 GB (sparse files): formatted, used, checked by `pfsdoctor`. Always on a 68030 with 64 MB: the checker keeps the bitmap in memory. | 20 min |

## Machines

Without `--machine` the checks run on an emulated A1200 with the first
ROM of `roms/`. `--machine MODEL[,CPU[,ROM]]` names another: an Amiberry
model (`A1200`, `A600`, `A4000`, ...), another CPU than the model's
(`68000` to `68060`), a ROM file of `roms/`. Given several times, the
checks run on each machine in turn, each with its own report, and
`machines.html` shows them side by side:

```sh
./pfs3-checker.py --check-packets --check-perf \
    --machine A1200 --machine A1200,68030 --machine A600,,kick31-a600.rom
```

A ROM has to fit its model, and the shell has to be that of Kickstart
2.04 or newer. A machine that does not reach a start-up sequence within
four minutes is reported as "no boot" and skipped.

## Directories

| Directory | Holds |
|-----------|-------|
| `roms/` | your Kickstart ROMs; by default the last by name with `1200` in its name, else the first |
| `workbench/` | your Workbench 3.1 disk image; the first `*.adf` (the boot floppies take their C commands from it) |
| `packages/` | the handler packages to test: directories or `.lha` archives |
| `images/` | the base volume `pfs.hdf`; made on first use from the package and the Workbench disk |
| `output/` | one directory a run (see below) |
| `lib/` | the checks (each also runs on its own; its header documents it) |
| `amiga/src/`, `amiga/bin/` | the Amiga programs the checks use (packet sender, clock, format call), source and executable |
| `tools/m68k/` | the floppy image tool (needed) and the assembler (only to rebuild `amiga/bin/`); filled by `--install-tools` |
| `work/` | scratch; safe to delete |

ROM, Workbench disk and packages are yours to supply; none is in the
repository and none may be redistributed with it.

## A run's output

```
output/<package>-<handler>-<date>/
    summary.json          package, handler, environment, every check's status
    <check>/stdout.txt    what the check printed
    <check>/result.json   packets, perf: every single check as data
    <check>/raw/          the logs from inside the emulated machine
    report.html           the report
    report.pdf            the same (needs Chromium or Chrome)
    PROMPT.md             the task for a reviewer
    review.json           the reviewer's answer (not made by the script)
```

## The review

The report states results; whether a finding is a defect of the handler,
a documented limit or a wrong expectation of the test is a reviewer's
call. The script ends by printing `PROMPT.md`: given to an assistant (or
a person) with access to the run's directory, it asks for a cross-check
of every finding against the raw logs and for one file, `review.json`:
a final statement, and for each finding its class (handler defect,
documented limit, test fault, follow-up, undecided), its severity (data
loss, wrong result, wrong error code, missing feature, none), an
assessment and the evidence.

    ./pfs3-checker.py --create-report output/RUN

puts it into section 3 of the report and beside each finding, and makes
the PDF again. The file is checked first: a class or severity that does
not exist, or a finding the results do not hold, and nothing of it is
taken; the report says so instead. Without `review.json` section 3 says
that there is no review yet.

## Requirements

- Linux, Python 3.8 or newer (standard library only).
- [Amiberry](https://amiberry.com) on the PATH; it runs without a window.
- [amitools](https://github.com/cnvogelg/amitools) (`pip install amitools`)
  for `xdftool` and `rdbtool`.
- `m68k-floppy` from [m68k](https://github.com/Attackwave/m68k):
  `./pfs3-checker.py --install-tools` fetches the latest release into
  `tools/m68k/` (Linux and macOS, x86-64 and arm64) and checks it against
  the release's checksums; `--install-tools v2.11.0` takes that release.
- Optional: Chromium or Chrome (PDF), `lha` (archives).

Or the container, which brings all of it but ROM, Workbench disk and
package:

```sh
docker build -t pfs3-checker .
docker run --rm \
    -v "$PWD/roms:/app/roms:ro" -v "$PWD/workbench:/app/workbench:ro" \
    -v "$PWD/packages:/app/packages:ro" -v "$PWD/output:/app/output" \
    -v "$PWD/images:/app/images" \
    pfs3-checker --check-all
```

(`images/` is mounted so the base volume is made once, not on every run.)

## Limits

- Emulation only: no real controller, no real medium, no real timing.
- Only the Kickstart ROMs you supply; nothing older than Kickstart 2.04.
- No power-loss test: the emulator hands writes to the image file in its
  own order, so a killed emulator is not a pulled plug.
- Packets carry valid arguments only.
- The checks of damaged and of large volumes run the CPU as fast as the
  host allows (hours otherwise). A run that stands still there is named
  with the last line of its log; whether real hardware stands still at
  the same place is not known.
- A check is "fail" when a line of its output is a finding (`findings`
  in its `check.json`); for the damaged volumes that is the expected
  result, not a verdict on the handler.
- Not sent at all: the handler's private repair packets and the 64 bit
  packets of the large-file variants (the report lists them).

## Trademarks

*Amiga*, *AmigaOS*, *Kickstart* and *Workbench* are trademarks of their
respective owners. This project is independent and contains no ROM,
library or other copyrighted code of theirs.
