# Operating pfs3-checker

This file is the whole task for an assistant that can run commands in
this directory: test a PFS3 handler package, review the results, make the
report. The person who started you wants the finished report and a short
summary, not questions along the way. Ask only where this file says to
stop.

## Rules

- The script measures, you operate and review. Do not edit, patch or work
  around anything in this repository: no change to `pfs3-checker.py`,
  `lib/`, `amiga/`, to result files or to a check that fails. A failing
  check is a result, not a problem to solve.
- The only file you write is `review.json` in the run's directory.
- Do not fetch Kickstart ROMs, Workbench disks or handler packages from
  anywhere. They are copyrighted; the person supplies them.
- One run at a time: the checks share `work/`, and a second run is turned
  away.
- No claim in your review without a file of the run behind it.

## 0. Native or in the container

If `amiberry` and `xdftool` are installed, or the person asks for it, run
the script natively: the commands below as they stand. Otherwise, or if
the person asks for the container, and `docker` is there:

    mkdir -p output images
    docker build -t pfs3-checker .
    C="docker run --rm -v $PWD/roms:/app/roms:ro -v $PWD/workbench:/app/workbench:ro -v $PWD/packages:/app/packages:ro -v $PWD/output:/app/output -v $PWD/images:/app/images pfs3-checker"

and every `./pfs3-checker.py ARGS` below is `$C ARGS`. (`output` and
`images` must exist before, and belong to you, or the container cannot
write to them.) The image holds the emulator, the tools and the browser;
`--install-tools` is not needed there.

## 1. Requirements

    ./pfs3-checker.py --check-requirements

- `m68k-floppy` missing: `./pfs3-checker.py --install-tools`, then check
  again.
- The Kickstart ROM, the Workbench disk or the handler package missing:
  **stop**. Tell the person which file goes into which directory (the
  output and `roms/README.md`, `workbench/README.md`,
  `packages/README.md` say it) and wait.
- Amiberry, amitools or Chromium missing: say what is missing and how the
  README installs it, or use the container (README, "Requirements") if
  Docker is there. Install system packages only if the person agrees.

Go on when the last line is `All requirements are met.`

## 2. The run

Unless the person named checks, a package (`--package`), a handler
(`--handler`) or machines (`--machine`), run every check on the default
machine. That takes about 100 minutes, more than a command of yours may
run: start it detached and look in on it.

    mkdir -p output
    RUN=output/run-$(date +%Y%m%d-%H%M%S)
    nohup ./pfs3-checker.py --check-all --output $RUN >$RUN.log 2>&1 &

In the container the same run is

    docker run -d --name pfs3-run ... pfs3-checker --check-all --output $RUN

with the mounts of `$C` in place of the dots, `docker logs pfs3-run` in
place of `$RUN.log`, and it is over when `docker ps` no longer lists
`pfs3-run` (`docker inspect -f '{{.State.ExitCode}}' pfs3-run` gives the
exit code; `docker rm pfs3-run` afterwards).

- `$RUN.log` gets a line for each check as it ends; `$RUN/summary.json`
  holds the checks done so far. Look every few minutes, not more often;
  single checks take between 1 and 45 minutes (`--help` lists them).
- The run is over when `$RUN.log` ends with the text of the review prompt,
  or when the process is gone. Exit code 1 means findings, not a broken
  run.
- A run that stops before its first check (a message in `$RUN.log`) is to
  be reported, not repaired.
- With several machines, `$RUN` holds one directory a machine, each a run
  of its own for step 3, and `machines.html` beside them.

## 3. The review

`$RUN/PROMPT.md` is the task: cross-check every finding against the raw
logs, give it a class and a severity, write `$RUN/review.json` in the
form shown there. Read the logs it points to; do not review from the
summary alone.

## 4. The report

    ./pfs3-checker.py --create-report $RUN

It prints what it does not accept in `review.json` and ends with exit
code 1 then: correct the file and run it again, until it ends with 0.

## 5. What to tell the person

In a few lines: where `report.pdf` and `report.html` are; how many
findings of which class and severity, the worst first; which checks did
not run or did not finish; and what you could not decide from the files.
