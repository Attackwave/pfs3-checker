#!/usr/bin/env python3
"""A PFS3 handler updated in a disk's RDB by its own tool, and taken back.

    python3 lib/pfsupd.py TOOLDIR [HANDLER]

PFS_HDF (images/pfs.hdf by default) carries an older handler in its
RDB. If it carries HANDLER itself (a base volume made from the same
package), the version in its filesystem header is set one lower, so that
the update is still a real write; the way back then writes the same file.
The reference Kickstart boots four times on one copy of it:

  1  pfsupdate CHECK, then the update with TOOLDIR/HANDLER, then the
     update once more (nothing to do)
  2  after the reboot: the handler's version, the volume listed and
     checked by TOOLDIR/pfsdoctor
  3  pfsupdate FORCE back to the handler the image came with (read out of
     its RDB here)
  4  after the reboot: version, listing, check

After each boot the RDB is read here: every filesystem header, its
version, whether its segment chain is whole and which file it holds. The
partition is checked with lib/pfscheck.py at the end. The logs stay in
work/pfsks<BENCH_TAG>/upd<N>.log.
"""
import hashlib, os, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import pfsks, pfscheck, pfsaio

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
D = "PDH0:"
LOOK = ["version %s >>ram:log" % D, 'echo "version rc $RC" >>ram:log', "dir %s >NIL:" % D,
        'echo "dir rc $RC" >>ram:log', "pfsdoctor %s CHECK NONINTERACTIVE >>ram:log" % D]
BOOTS = [
    ["pfsupdate c:new %s CHECK >>ram:log" % D, 'echo "check rc $RC" >>ram:log',
     "pfsupdate c:new %s >>ram:log" % D, 'echo "update rc $RC" >>ram:log',
     "pfsupdate c:new %s >>ram:log" % D, 'echo "again rc $RC" >>ram:log',
     "pfsupdate c:new %s CHECK >>ram:log" % D, 'echo "check rc $RC" >>ram:log'],
    LOOK,
    ["pfsupdate c:old %s >>ram:log" % D, 'echo "older rc $RC" >>ram:log',
     "pfsupdate c:old %s FORCE >>ram:log" % D, 'echo "force rc $RC" >>ram:log'],
    LOOK,
]


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    tools = sys.argv[1]
    os.environ.setdefault("PFSKS_WAIT", "900")
    os.makedirs(pfsks.OUT, exist_ok=True)
    hdf = os.path.abspath(os.path.join(pfsks.OUT, "upd.hdf"))
    shutil.copy(SRC, hdf)
    handler = os.path.join(tools, sys.argv[2] if len(sys.argv) > 2 else "pfs3aio")
    new = open(handler, "rb").read()
    first = pfsaio.handlers(open(hdf, "rb").read(1 << 20))
    old = os.path.join(pfsks.OUT, "old-handler")
    open(old, "wb").write(first[0][3])
    known = {hashlib.sha1(first[0][3]).hexdigest(): "the old handler",
             hashlib.sha1(new + bytes(-len(new) % 4)).hexdigest(): "the new handler"}
    if len(known) == 1:                     # the base was made with this handler
        d = bytearray(open(hdf, "rb").read())
        blk, ver = first[0][0], first[0][2]
        pfsaio.p32(d, blk * 512 + 36, max(ver[0] - 1, 0) << 16)
        pfsaio.rdb_sum(d, blk)
        open(hdf, "wb").write(d)
        print("  the base volume carries the handler under test: its header says %d.0 now, the update writes "
              "the same file; the way back (boots 3, 4) has nothing older to write" % max(ver[0] - 1, 0))

    def rdb(when):
        d = open(hdf, "rb").read(1 << 20)
        print("  RDB %s:" % when)
        for blk, dt, ver, data in pfsaio.handlers(d):
            what = "CHAIN BROKEN" if data is None else known.get(
                hashlib.sha1(data).hexdigest(), known.get(hashlib.sha1(data.rstrip(b"\0")).hexdigest(), "%d bytes, unknown" % len(data)))
            print("    header in block %d, DosType %08X, version %d.%d: %s" % (blk, dt, ver[0], ver[1], what))

    rdb("before")
    extra = ["Version", (os.path.join(tools, "pfsupdate"), "pfsupdate"),
             (handler, "new"), (old, "old")]
    for n, cmds in enumerate(BOOTS, 1):
        script = "\n".join(["failat 21", 'echo "boot %d" >ram:log' % n] + cmds
                           + ["copy ram:log df0:log quiet", "wait 10", 'echo "done" >df0:result', ""])
        adf = pfsks.boot_disk(script, os.path.join(tools, "pfsdoctor"), extra)
        done = pfsks.run(hdf, adf, cancel=True)
        try:
            log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
        except Exception:
            log = ""
        open(os.path.join(pfsks.OUT, "upd%d.log" % n), "w").write(log)
        print("boot %d %s" % (n, "" if done else "HUNG"))
        for l in log.splitlines():
            if l.strip(". ") and not l.endswith("...") and not l.startswith(("Reserved", "First", "Last", "Free", "Always", "Total", "Option", "boot")):
                print("    " + l[:150])
        rdb("after boot %d" % n)
    img = open(hdf, "rb").read()
    errs = pfscheck.Check(img[pfscheck.rdb_offset(img):]).run()
    print("pfsupd: partition %s" % ("; ".join(errs[:3]) or "clean"))


if __name__ == "__main__":
    main()
