#!/usr/bin/env python3
"""The base volume the checks start from, made from nothing.

    python3 lib/mkbase.py OUT.hdf TOOLDIR [HANDLER]

An 8 MB hard disk image with an RDB (amitools' rdbtool): the handler file
TOOLDIR/HANDLER (pfs3aio by default) in its filesystem header blocks and
one partition PDH0 of type PFS\\3. Kickstart then boots a floppy,
TOOLDIR/pfsformat formats the partition and the Workbench disk (in DF1:)
is copied onto it, so the volume holds files and directories to read,
damage and repair. TOOLDIR/pfsdoctor and lib/pfscheck.py check the result.
"""
import os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import pfsks, pfscheck


def bare(out, handler):
    """the image with its RDB, the partition not formatted"""
    m = re.search(rb"\$VER: [^\0\n]*? (\d+)\.(\d+)", open(handler, "rb").read())
    ver = "%d.%d" % (int(m.group(1)), int(m.group(2))) if m else "0.0"
    if os.path.exists(out):
        os.remove(out)
    subprocess.run(["rdbtool", out, "create", "chs=65,4,63", "+", "init", "rdb_cyls=2", "+",
                    "fsadd", handler, "dostype=PFS3", "version=" + ver, "+",
                    "fill", "name=PDH0", "dostype=PFS3"], check=True, stdout=subprocess.DEVNULL)


def populated(out, tooldir, handler="pfs3aio"):
    """-> the findings (none: the volume is formatted, filled and clean)"""
    bare(out, os.path.join(tooldir, handler))
    script = "\n".join([
        "failat 21", 'echo "" >ram:enter',
        "pfsformat DEVICE=PDH0: NAME=Base QUICK <ram:enter >ram:log", 'echo "format rc $RC" >>ram:log',
        "copy DF1: PDH0: all quiet clone", 'echo "copy rc $RC" >>ram:log',
        "pfsdoctor PDH0: CHECK NONINTERACTIVE >>ram:log", "copy ram:log df0:log", "wait 5",
        'echo "done" >df0:result', ""])
    adf = pfsks.boot_disk(script, os.path.join(tooldir, "pfsdoctor"), [(os.path.join(tooldir, "pfsformat"), "pfsformat")])
    done = pfsks.run(os.path.abspath(out), adf, cancel=True,
                     more=["-1", pfsks.rb.WB, "-s", "floppy1type=0", "-s", "nr_floppies=2"])
    log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
    bad = [l for l in log.splitlines() if l.startswith(("ERROR", "DOCTOR ERROR", "WARNING")) or (" rc " in l and not l.endswith(" rc 0"))]
    if not done:
        bad.append("the run did not end")
    if "copy rc 0" not in log:
        bad.append("the Workbench disk was not copied")
    img = open(out, "rb").read()
    c = pfscheck.Check(img[pfscheck.rdb_offset(img):])
    bad += c.run()
    print("mkbase: %d files, %s" % (len(c.files), "; ".join(bad[:4]) or "clean"))
    return bad


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(1 if populated(sys.argv[1], sys.argv[2], *sys.argv[3:4]) else 0)
