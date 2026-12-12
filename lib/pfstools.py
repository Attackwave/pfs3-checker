#!/usr/bin/env python3
"""A PFS3 handler's format and tools under Kickstart, each volume they make
checked by the handler's checker and read on the host.

    python3 lib/pfstools.py TOOLDIR [512 1024 2048 4096]

TOOLDIR holds pfsformat, pfsdoctor, setfnsize, setdeldir, setlargefile,
pfsupdate and the handler file pfs3aio. For each block size a fresh copy
of PFS_HDF (the handler in its RDB, see lib/pfsaio.py) gets
de_SectorPerBlock set in its partition block (the handler's block is
de_SizeBlock * 4 * de_SectorPerBlock bytes), Kickstart boots a floppy
and formats PDH0: with pfsformat, copies its C commands there, and
pfsdoctor checks the result. With 512 the tools' options are tried as
well, each followed by its return code. lib/pfscheck.py then reads the
image on the host.

The logs stay in work/pfsks<BENCH_TAG>/tools<SIZE>.log.
"""
import hashlib, os, shutil, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import pfsks, pfscheck, pfsaio

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
D = "PDH0:"
FMT = "pfsformat DEVICE=%s NAME=%%s QUICK %%s <ram:enter >>ram:log" % D

# (commands, the return code expected: 0, or not 0) -- 512 only
HANDLER = os.environ.get("PFS_HANDLER", "pfs3aio")       # the file of TOOLDIR that is in the RDB
LARGE = "largefile" in HANDLER
TOOLS = [
    (FMT % ("N" * 31, ""), 20, "a volume name of 31 characters"),
    (FMT % ("a/b", ""), 20, "a volume name with a slash"),
    (FMT % ("X", "FNSIZE=20"), 20, "FILENAMESIZE below 32"),
    (FMT % ("X", "FNSIZE=108"), 20, "FILENAMESIZE above 107"),
    (FMT % ("X", "DD=40"), 20, "DELDIRBLOCKS above 32"),
    ("pfsformat DEVICE=%sc NAME=X QUICK <ram:enter >>ram:log" % D, 20, "a path as the device"),
    (FMT % ("Second", "FNSIZE=64 DD=4 NOICONS"), 0, "format with FNSIZE=64 DD=4"),
    ("setfnsize %s >>ram:log" % D, 0, "setfnsize shows the limit"),
    ("echo a >%s%s" % (D, "s" * 63), 0, "a name of 63 characters"),
    ("echo a >%s%s" % (D, "t" * 70), 0, "a name of 70 characters (cut to 63)"),
    ("list %s lformat %%n >>ram:log" % D, 0, "the names as stored"),
    ("setfnsize %s 40 >>ram:log" % D, 20, "setfnsize to a smaller limit"),
    ("setfnsize %s 107 >>ram:log" % D, 0, "setfnsize to 107"),
    ("echo a >%s%s" % (D, "u" * 106), 0, "a name of 106 characters"),
    ("setdeldir %s >>ram:log" % D, 0, "setdeldir shows the size"),
    ("setdeldir %s 8 >>ram:log" % D, 0, "setdeldir to 8"),
    ("setdeldir %s 40 >>ram:log" % D, 20, "setdeldir above 32"),
    ("echo a >%sgone" % D, 0, ""),
    ("delete %sgone" % D, 0, ""),
    ("list %s.DELDIR >>ram:log" % D, 0, "the deleted file in .DELDIR"),
    ("copy %s.DELDIR/gone#? %sback" % (D, D), 0, "the deleted file copied back"),      # (listed as gone@N)
    ("setdeldir %s 0 >>ram:log" % D, 0, "setdeldir to 0"),
    # (a handler without large files does not know the command at all)
    ("setlargefile %s >>ram:log" % D, 0 if LARGE else 10, "setlargefile shows the state" if LARGE else "setlargefile with a handler without large files"),
    ("setlargefile %s ENABLE >>ram:log" % D, 0 if LARGE else 20, "setlargefile ENABLE"),
    ("pfsupdate c:pfs3aio %s CHECK >>ram:log" % D, 0, "pfsupdate CHECK with the handler the RDB has"),
    ("pfsupdate c:Dir %s CHECK >>ram:log" % D, 10, "pfsupdate with a file that is no handler"),
    ("pfsdoctor %s INFO >>ram:log" % D, 0, "pfsdoctor INFO"),
]


def script(size):
    out = ["failat 21", 'echo "tools %d" >ram:log' % size, 'echo "" >ram:enter',
           FMT % ("Fresh%d" % size, ""), 'echo "format rc $RC" >>ram:log',
           "info %s >>ram:log" % D, "makedir %scmds" % D, "copy df0:c %scmds all quiet" % D,
           'echo "copy rc $RC" >>ram:log', "dir %s all >>ram:log" % D,
           "pfsdoctor %s CHECK NONINTERACTIVE >>ram:log" % D, 'echo "check rc $RC" >>ram:log',
           "copy ram:log df0:log quiet"]
    if size == 512:
        for i, (cmd, _, _) in enumerate(TOOLS):
            out += ['echo "tool %d" >>ram:log' % i, cmd, 'echo "rc $RC" >>ram:log']
            if i % 6 == 5:
                out.append("copy ram:log df0:log quiet")
        out += ["pfsdoctor %s CHECK NONINTERACTIVE >>ram:log" % D, 'echo "check rc $RC" >>ram:log']
    out += ["copy ram:log df0:log quiet", "wait 10", 'echo "done" >df0:result', ""]
    return "\n".join(out)


def image(size, hdf):
    d = bytearray(open(SRC, "rb").read())
    part = pfscheck.part_block(d)
    struct.pack_into(">I", d, part + 128 + 16, size // 512)       # de_SectorPerBlock
    pfsaio.rdb_sum(d, part // 512)
    open(hdf, "wb").write(d)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    tools = sys.argv[1]
    os.environ.setdefault("PFSKS_WAIT", "1500")
    names = ("pfsformat", "setfnsize", "setdeldir", "setlargefile", "pfsupdate")
    extra = ["Info", "Search"] + [(os.path.join(tools, t), t) for t in names] + [(os.path.join(tools, HANDLER), "pfs3aio")]
    for size in [int(a) for a in sys.argv[2:]] or [512, 1024, 2048, 4096]:
        hdf = os.path.abspath(os.path.join(pfsks.OUT, "tools%d.hdf" % size))
        os.makedirs(pfsks.OUT, exist_ok=True)
        image(size, hdf)
        adf = pfsks.boot_disk(script(size), os.path.join(tools, "pfsdoctor"), extra)
        done = pfsks.run(hdf, adf, cancel=True)
        log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
        open(os.path.join(pfsks.OUT, "tools%d.log" % size), "w").write(log)
        files = {}
        for l in pfsks.rb.floppy(adf, "--list", "c").decode("latin-1").splitlines():
            n = l.split()[-1] if l.split() else ""
            try:
                files[n] = hashlib.sha1(pfsks.rb.floppy(adf, "--extract", "c/" + n)).hexdigest()
            except Exception:
                pass
        rcs = " ".join(l for l in log.splitlines() if l.startswith(("format rc", "copy rc", "check rc")))
        # the checker's lines only: those before the first tool and after the last one's return code
        own = log.split("tool ")[0] + log.split("tool ")[-1].split("\nrc ", 1)[-1] if "tool " in log else log
        errs = [l for l in own.splitlines() if l.startswith(("ERROR", "DOCTOR ERROR", "WARNING"))]
        img = open(hdf, "rb").read()
        try:
            host = pfscheck.Check(img[pfscheck.rdb_offset(img):]).run()
            host = "host check: %s" % ("; ".join(host[:2]) or "clean")
        except Exception as e:
            host = "host check cannot read it (%s)" % str(e)[:50]
        print("%4d  %s  %s; doctor: %s; %s" % (size, "ran" if done else "HUNG", rcs,
                                               "; ".join(errs[:3]) or "no finding", host), flush=True)
        if size == 512:
            parts = log.split("tool ")[1:]
            for p in parts:
                i = int(p.split("\n", 1)[0])
                rc = [int(l[3:]) for l in p.splitlines() if l.startswith("rc ")]
                cmd, want, what = TOOLS[i]
                if not what:
                    continue
                ok = rc and (rc[0] == 0) == (want == 0)
                print("      %-8s rc %-3s %s" % ("ok" if ok else "DIFFERS", rc[0] if rc else "-", what))


if __name__ == "__main__":
    main()
