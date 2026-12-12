#!/usr/bin/env python3
"""Large PFS3 volumes: formatted and used by the handler under Kickstart and
checked by the handler's checker.

    python3 lib/pfsbig.py PFSDOCTOR [SIZE_MB ...]      (default 6144 112640)

For each size (over about 5 GB the volume gets superindex blocks, over
about 104 GB reserved blocks of 2 KB):

  1  lib/mkpfs.py: the partition grown to SIZE_MB (a sparse file) and
     formatted by the handler in PFS_HDF's RDB
  2  lib/pfsks.py --doctor: Kickstart lists it, writes and deletes a
     file; PFSDOCTOR checks before and after

After each step lib/pfscheck.py reads the image on the host. Output and
logs in work/pfsbig/.
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
OUT = os.path.join("work", "pfsbig")
os.environ.setdefault("PFS_FAST", "1")              # (what ends up on the disk is checked, not timing)


def host(hdf):
    r = subprocess.run([sys.executable, "lib/pfscheck.py", hdf], capture_output=True, text=True)
    lines = (r.stdout + r.stderr).strip().splitlines()
    return "host check: " + ("; ".join(lines[-3:]) if lines else "nothing")


def doctor(tool, hdf, log):
    env = dict(os.environ, PFSKS_WAIT=os.environ.get("PFSKS_WAIT", "3000"))
    r = subprocess.run([sys.executable, "lib/pfsks.py", hdf, "--doctor", tool], capture_output=True, text=True, env=env)
    open(log, "w").write(r.stdout + r.stderr)
    keep = [l for l in r.stdout.splitlines() if l.startswith(("ERROR", "DOCTOR ERROR", "WARNING", "FIXED", "doctor", "pfsks:"))
            or " rc " in l or l.startswith(("Reserved blocksize", "Total blocks", "Option mask"))]
    return keep


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    tool = sys.argv[1]
    os.makedirs(OUT, exist_ok=True)
    for mb in [int(a) for a in sys.argv[2:]] or [6144, 112640]:
        hdf = os.path.join(OUT, "big%d.hdf" % mb)
        print("== %d MB" % mb, flush=True)
        r = subprocess.run([sys.executable, "lib/mkpfs.py", hdf, str(mb)], capture_output=True, text=True,
                           env=dict(os.environ, MKPFS_WAIT="2400"))
        print("  1 format: " + " | ".join((r.stdout + r.stderr).strip().splitlines()[-3:]), flush=True)
        print("    " + host(hdf), flush=True)
        for l in doctor(tool, hdf, os.path.join(OUT, "ks1_%d.log" % mb)):
            print("  2 " + l[:150], flush=True)
        print("    " + host(hdf), flush=True)


if __name__ == "__main__":
    main()
