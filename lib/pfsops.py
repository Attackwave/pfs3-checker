#!/usr/bin/env python3
"""Everyday operations on a PFS3 volume under the reference Kickstart.

    python3 lib/pfsops.py PFSDOCTOR [TOOLDIR]

Kickstart boots a floppy and works on PDH0: of a fresh copy of PFS_HDF
(images/pfs.hdf by default) with the handler in its RDB: every step is
a few AmigaDOS commands, each followed by its return code in the log. The
steps and what a volume is expected to answer are in STEPS. Afterwards
PFSDOCTOR checks the partition, and lib/pfscheck.py the image. With
TOOLDIR its setfnsize and setdeldir are on the floppy for the steps that
use them.

A step's verdict is the list of return codes against the expected ones:
0 ok, 5 warn, 10 error, 20 failure. The log stays in work/pfsks/ops.log. BENCH_TAG lets it run beside another
Kickstart run.
"""
import os, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import pfsks, pfscheck

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
D = "PDH0:"
A79, A80 = "c" * 79, "c" * 80
N31, N32, N100 = "n" * 31, "m" * 32, "L" * 100

# (name, what it shows, commands, the return codes expected)
STEPS = [
    ("comment79", "a comment of 79 characters is taken", ["echo a >%sc79" % D, 'filenote %sc79 "%s"' % (D, A79)], [0, 0]),
    ("comment80", "a comment of 80 characters is refused", ["echo a >%sc80" % D, 'filenote %sc80 "%s"' % (D, A80)], [0, 20]),
    ("name31", "a name of 31 characters", ["echo a >%s%s" % (D, N31), "type %s%s >NIL:" % (D, N31)], [0, 0]),
    ("name32", "a name of 32 characters on a volume with file name size 32", ["echo a >%s%s" % (D, N32), "type %s%s >NIL:" % (D, N32)], [None, None]),
    ("nowrite", "a file without the W bit is not overwritten",
     # (Copy, not a redirection: a redirection that fails derails the script under failat 21)
     ["echo keep >%sro" % D, "protect %sro rd" % D, "copy ram:log %sro" % D, "search %sro keep quiet" % D], [0, 0, 20, 0]),
    ("nodelete", "a file without the D bit is not deleted",
     ["echo keep >%snd" % D, "protect %snd rw" % D, "delete %snd" % D, "type %snd >NIL:" % D], [0, 0, 20, 0]),
    ("rename", "rename within a directory and into another",
     ["echo a >%sr1" % D, "rename %sr1 %sr2" % (D, D), "makedir %srd" % D, "rename %sr2 %srd/r3" % (D, D), "type %srd/r3 >NIL:" % D], [0] * 5),
    ("renameover", "rename onto an existing name is refused", ["echo a >%so1" % D, "echo b >%so2" % D, "rename %so1 %so2" % (D, D)], [0, 0, 20]),
    ("hardlink", "a hard link reads its file, also after the file is rewritten",
     ["echo one >%sh1" % D, "makelink %sh2 %sh1 hard" % (D, D), "search %sh2 one quiet" % D,
      "echo second-and-longer >%sh1" % D, "search %sh2 longer quiet" % D, "list %sh2 >>df0:log" % D], [0] * 6),
    ("linkdelete", "deleting the file keeps the link's data", ["delete %sh1" % D, "search %sh2 longer quiet" % D], [0, 0]),
    # (soft links: the Workbench 3.1 MakeLink makes none; lib/pfspkt.py sends the packet)
    ("deep", "a tree 16 levels deep",
     ["makedir " + D + "/".join(["d"] * k) for k in range(1, 17)] + ["echo a >%s%s/f" % (D, "/".join(["d"] * 16)),
      "type %s%s/f >NIL:" % (D, "/".join(["d"] * 16))], [0] * 18),
    ("many", "300 files in one directory, then every second one deleted, then renamed to longer names",
     ["makedir %smany" % D] + ["echo a >%smany/f%03d" % (D, i) for i in range(300)]
     + ["delete %smany/f%03d quiet" % (D, i) for i in range(0, 300, 2)]
     + ["rename %smany/f%03d %smany/a-longer-name-%03d" % (D, i, D, i) for i in range(1, 300, 2)]
     + ["list %smany lformat %%n >ram:many" % D, "search ram:many a-longer-name-299 quiet"], [0] * 603),
    ("deldir", "a deleted file is listed in .DELDIR", ["echo a >%sdd1" % D, "delete %sdd1" % D, "list %s.DELDIR >>df0:log" % D], [0, 0, 0]),
    ("full", "the disk filled: the copy that does not fit fails and leaves no part of itself",
     ["copy df0:c %sfill0 all quiet" % D] + ["copy %sfill0 %sfill%d all quiet" % (D, D, i) for i in range(1, 80)]
     + ["info %s >>df0:log" % D, "delete %sfill#? all quiet" % D, "info %s >>df0:log" % D], None),
    # last: the step a run has stopped in
    ("version", "the handler's version", ["version %s >>df0:log" % D], [0]),
]


def script():
    """the log grows in RAM: and goes to the floppy once a step (a line a
    floppy write wore the emulator's drive into write protection)"""
    out = ["failat 21", 'echo "ops" >ram:log']
    for name, what, cmds, _ in STEPS:
        out += ['echo "step %s" >>ram:log' % name, "copy ram:log df0:log quiet"]
        for c in cmds:
            out += [c.replace(">>df0:log", ">>ram:log"), 'echo "rc $RC" >>ram:log']
    out += ['echo "step check" >>ram:log', "pfsdoctor PDH0: CHECK NONINTERACTIVE >>ram:log",
            "copy ram:log df0:log quiet", "wait 10", 'echo "done" >df0:result', ""]
    return "\n".join(out)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    os.environ.setdefault("PFSKS_WAIT", "3000")
    extra = ["Protect", "Rename", "Version", "Search", "Info"]
    if len(sys.argv) > 2:
        extra += [(os.path.join(sys.argv[2], t), t) for t in ("setfnsize", "setdeldir")]
    hdf = os.path.abspath(os.path.join(pfsks.OUT, "ops.hdf"))
    os.makedirs(pfsks.OUT, exist_ok=True)
    shutil.copy(SRC, hdf)
    adf = pfsks.boot_disk(script(), sys.argv[1], extra)
    done = pfsks.run(hdf, adf, cancel=True)
    log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
    open(os.path.join(pfsks.OUT, "ops.log"), "w").write(log)
    parts = log.split("step ")[1:]
    got = {p.split("\n", 1)[0]: [int(l[3:]) for l in p.splitlines() if l.startswith("rc ")] for p in parts}
    bad = 0
    for name, what, cmds, want in STEPS:
        rcs = got.get(name)
        if rcs is None:
            v = "not reached"
        elif want is None:              # full: a copy fails for want of room; info, delete, info after it work
            if any(rcs[:-3]) and rcs[-3:] == [0, 0, 0]:
                v = "as expected (full after %d copies)" % next(i for i, r in enumerate(rcs) if r)
            else:
                v = "DIFFERS: %d of %d commands returned 0, the last three %s" % (rcs.count(0), len(rcs), rcs[-3:])
                bad += 1
        elif len(rcs) == len(want) and all(w is None or bool(w) == bool(r) for w, r in zip(want, rcs)):
            v = "as expected"
        else:
            v = "DIFFERS: " + " ".join(map(str, rcs if len(rcs) < 12 else [i for i, r in enumerate(rcs) if r][:12]))
            bad += 1
        print("%-11s %-38s %s" % (name, v, what))
    img = open(hdf, "rb").read()
    errs = pfscheck.Check(img[pfscheck.rdb_offset(img):]).run()
    print("pfsops: %s, %d steps differ, image check: %s" % (
        "ran" if done else "HUNG", bad, "; ".join(errs[:3]) or "clean"))


if __name__ == "__main__":
    main()
