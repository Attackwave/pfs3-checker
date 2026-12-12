#!/usr/bin/env python3
"""A PFS3 hard disk of any size, formatted by the reference filesystem.

    python3 lib/mkpfs.py OUT.hdf SIZE_MB [ROM]

The RDB of images/pfs.hdf (its PFS3 handler in the filesystem header
blocks) is copied with the partition grown to SIZE_MB; the file stays
sparse. Kickstart (ROM, the A1200 3.2.3 image by default) then boots a
floppy whose start-up sequence formats the partition (amiga/src/pfsfmt.s:
dos.library Format) -- the handler picks the layout a disk of that size
gets (over about 5 GB superindex blocks, over about 104 GB 2 KB blocks).

Needs a Workbench disk in workbench/ (the boot block).
"""
import os, struct, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import emu as rb
import pfscheck

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
OUT = os.path.join("work", "mkpfs")
ROM = rb.ROM
SCRIPT = """c/pfsfmt >df0:fmtlog
wait 10
echo "formatted" >df0:result
"""


def u32(b, o): return struct.unpack_from(">I", b, o)[0]
def p32(b, o, v): struct.pack_into(">I", b, o, v)


def fix_sum(b, blk):
    """An RDB block's checksum (offset 8): its SummedLongs add up to 0."""
    o = blk * 512
    n = u32(b, o + 4)
    p32(b, o + 8, 0)
    s = sum(u32(b, o + 4 * i) for i in range(n)) & 0xFFFFFFFF
    p32(b, o + 8, (-s) & 0xFFFFFFFF)


def make_hdf(dst, size_mb):
    d = bytearray(open(SRC, "rb").read())
    heads, spt = u32(d, 0x48), u32(d, 0x44)
    cylbytes = heads * spt * 512
    part = pfscheck.part_block(d)              # (not always block 1: the handler's blocks may come first)
    env = part + 128
    lowcyl = u32(d, env + 4 * 9)
    cyls = lowcyl + (size_mb << 20) // cylbytes
    p32(d, env + 4 * 10, cyls - 1)            # PART DE_HIGHCYL
    p32(d, 0x40, cyls)                         # RDSK rdb_Cylinders
    p32(d, 0x8C, cyls - 1)                     # RDSK rdb_HiCylinder
    fix_sum(d, 0)
    fix_sum(d, part // 512)
    start = lowcyl * cylbytes
    with open(dst, "wb") as f:
        f.write(bytes(d[:start]))              # the RDB area; the partition unformatted
        f.truncate(cyls * cylbytes)            # sparse
    return cyls - lowcyl


def boot_disk():
    os.makedirs(OUT, exist_ok=True)
    adf = os.path.join(OUT, "format_boot.adf")
    if os.path.exists(adf):
        os.remove(adf)
    rb.floppy(adf, "--format", "MkPFS", "--ffs", "--make-dir", "c", "--make-dir", "s")
    fmt = rb.build("pfsfmt")
    rb.floppy(adf, "--add-file", fmt, "c/pfsfmt")
    wait = os.path.join(OUT, "Wait")
    open(wait, "wb").write(rb.floppy(rb.WB, "--extract", "C/Wait"))
    rb.floppy(adf, "--add-file", wait, "c/Wait")
    ss = os.path.join(OUT, "startup-sequence")
    open(ss, "w").write(SCRIPT)
    rb.floppy(adf, "--add-file", ss, "s/startup-sequence")
    boot = bytearray(rb.floppy(rb.WB, "--bootblock"))
    boot[3] = 1
    img = bytearray(open(adf, "rb").read())
    img[:1024] = boot
    open(adf, "wb").write(img)
    rb.floppy(adf, "--fix-bootblock")
    return adf


def ipc(env, *lines):
    """Each line a connection of its own: the emulator takes one command
    per connection."""
    import socket
    for line in lines:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(os.path.join(env["XDG_RUNTIME_DIR"], "amiberry.sock"))
        s.sendall((line + "\n").encode())
        time.sleep(0.3)
        s.close()
    time.sleep(1)


def shot(env, png):
    ipc(env, "SCREENSHOT\t%s" % os.path.abspath(png))


def confirm(env):
    """Left Amiga + V: the positive gadget of a requester -- the handler
    asks for an OK before it takes a partition over 104 GB."""
    ipc(env, "SEND_KEY\t%d\t1" % 0x66, "SEND_KEY\t%d\t1" % 0x34,
        "SEND_KEY\t%d\t0" % 0x34, "SEND_KEY\t%d\t0" % 0x66)


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    dst, size_mb = sys.argv[1], int(sys.argv[2])
    rom = sys.argv[3] if len(sys.argv) > 3 else ROM
    cyls = make_hdf(dst, size_mb)
    adf = boot_disk()
    log = open(os.path.join(OUT, "kick.log"), "w")
    env = rb.env()
    emu = subprocess.Popen(rb.amiberry(adf, rom, os.path.abspath(dst)), env=env, stdout=log, stderr=log)
    try:
        deadline = time.time() + int(os.environ.get("MKPFS_WAIT", "900"))
        start = time.time()
        while time.time() < deadline:
            time.sleep(5)
            if size_mb > 104 * 1024 and 60 < time.time() - start < 120:
                confirm(env)
            try:
                res = rb.floppy(adf, "--extract", "result")
            except subprocess.CalledProcessError:
                continue
            if b"formatted" in res:
                break
        else:
            shot(env, os.path.join(OUT, "stuck.png"))
            sys.exit("no result; screen in %s/stuck.png" % OUT)
    finally:
        # quit, not killed: the emulator hands a hard file's last writes to
        # the host file only as it ends
        emu.terminate()
        try:
            emu.wait(60)
        except subprocess.TimeoutExpired:
            emu.kill()
    try:
        print(rb.floppy(adf, "--extract", "fmtlog").decode("latin-1", "replace"))
    except subprocess.CalledProcessError:
        pass
    print("%s: %d cylinders, %d MB" % (dst, cyls, size_mb))


if __name__ == "__main__":
    main()
