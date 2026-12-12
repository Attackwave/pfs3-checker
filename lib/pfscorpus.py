#!/usr/bin/env python3
"""Damaged PFS3 volumes, one kind of damage each, and what is still read.

    python3 lib/pfscorpus.py make            the images, work/pfscorpus/NAME.hdf
    python3 lib/pfscorpus.py doctor PFSDOCTOR [NAME..]
                                              the handler in the images' RDB and
                                              its checker, under Kickstart
    python3 lib/pfscorpus.py probe NAME..    the handler alone on the file the
                                              file damages bend: return code, bytes
    python3 lib/pfscorpus.py list

Each image is PFS_HDF (images/pfs.hdf by default) with one structure
bent, so a result belongs to one cause. The damages are the kinds a PFS3
handler and its checker are known to meet: chains that loop or leave the
disk, entries of impossible sizes, blocks that lost their id, index blocks
named twice, a rootblock that is gone.

doctor boots the reference Kickstart for each image (lib/pfsks.py; the
handler is the one in PFS_HDF's RDB, see lib/pfsaio.py): the handler
lists the partition and reads every file (the return codes and "bad NAME"
for a file Type failed on go to the log), then PFSDOCTOR runs REPAIR, and
the image as it is left is read here with lib/pfscheck.py: the files
whose bytes are the undamaged volume's are what the repair saved. The
logs stay in work/pfscorpus/NAME.log.
"""
import hashlib, os, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import pfscheck

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
OUT = os.environ.get("PFSCORPUS_OUT", os.path.join("work", "pfscorpus"))


def u32(d, o): return struct.unpack_from(">I", d, o)[0]
def p32(d, o, v): struct.pack_into(">I", d, o, v & 0xFFFFFFFF)


class Vol:
    """The partition of an image, writable, with the places damage goes to."""
    def __init__(self, img):
        self.img, self.off = img, pfscheck.rdb_offset(img)
        self.c = pfscheck.Check(bytes(img[self.off:]))
        assert not self.c.run(), "%s is not clean to start with" % SRC
        self.files = sorted(self.c.files, key=lambda f: -f[2])      # largest first
        self.dirs = [(a, n) for d, t, a, n, _ in self.c.entries if t == 2 and d == 5]

    def anode(self, nr):
        """the image offset of anode nr (clustersize, blocknr, next)"""
        c = self.c
        seq, slot = (nr >> 16, nr & 0xFFFF) if c.split else divmod(nr, c.apb)
        return self.off + u32(c.index_block(seq // c.ipb), 12 + 4 * (seq % c.ipb)) * 512 + 16 + 12 * slot

    def dirblock(self, anodenr):
        """the image offset of a directory's first block"""
        return self.off + u32(self.img, self.anode(anodenr) + 4) * 512

    def entry(self, diranode, name):
        """the image offset of an entry in a directory's first block"""
        o = self.dirblock(diranode) + 20
        while self.img[o]:
            if bytes(self.img[o + 18:o + 18 + self.img[o + 17]]).decode("latin-1") == name:
                return o
            o += self.img[o]
        raise KeyError(name)

    def root_entries(self):
        o, out = self.dirblock(5) + 20, []
        while self.img[o]:
            out.append(o)
            o += self.img[o]
        return out

    def rootfile(self, k=0):
        """the k-th largest file of the root's first block -> (offset, anode)"""
        es = sorted((e for e in self.root_entries() if self.img[e + 1] == 0xFD),
                    key=lambda e: -u32(self.img, e + 6))
        return es[k], u32(self.img, es[k] + 2)


def none(v): pass

def dirloop(v):
    "the root directory's anode leads back to itself"
    p32(v.img, v.anode(5) + 8, 5)

def pastdisk(v):
    "a file's extent starts past the end of the disk"
    e, an = v.rootfile(0)
    p32(v.img, v.anode(an) + 4, v.c.disksize + 16)

def hugeextent(v):
    "a file's extent runs past the end of the disk"
    e, an = v.rootfile(0)
    p32(v.img, v.anode(an), 0xFFFFFFF0)

def oddentry(v):
    "a directory entry of odd length"
    v.img[v.root_entries()[1]] |= 1

def longfile(v):
    "a file longer than its blocks"
    e, an = v.rootfile(0)
    p32(v.img, e + 6, u32(v.img, e + 6) + 100000)

def resdata(v):
    "a file's data in the reserved area"
    e, an = v.rootfile(0)
    p32(v.img, v.anode(an) + 4, v.c.firstres + 4 * v.c.cluster)

def abtwice(v):
    "an anode block named twice in its index block"
    ib = v.off + v.c.idxblocks[0] * 512 if not v.c.super else None
    assert ib, "a volume with superindex blocks"
    p32(v.img, ib + 12 + 4, u32(v.img, ib + 12))

def ibnoid(v):
    "the first anode index block lost its id"
    o = v.off + v.c.idxblocks[0] * 512
    v.img[o:o + 2] = b"\0\0"

def abnoid(v):
    "the first anode block lost its id"
    o = v.off + u32(v.c.index_block(0), 12) * 512
    v.img[o:o + 2] = b"\0\0"

def dbnoid(v):
    "a subdirectory's block lost its id"
    o = v.dirblock(v.dirs[0][0])
    v.img[o:o + 2] = b"\0\0"

def dbparent(v):
    "a subdirectory's block names another parent"
    p32(v.img, v.dirblock(v.dirs[0][0]) + 16, 0x7FFF)

def dbanode(v):
    "a subdirectory's block names another anode as its own"
    p32(v.img, v.dirblock(v.dirs[0][0]) + 12, 0x7FFF)

def commentpast(v):
    "a comment that runs past its entry"
    e = v.root_entries()[1]
    v.img[e + 18 + v.img[e + 17]] = 200

def chainpast(v):
    "the last entry of a directory block runs past the block"
    v.img[v.root_entries()[-1]] = 254

def shortentry(v):
    "an entry shorter than an entry's fixed part"
    v.img[v.root_entries()[1]] = 6

def filedir(v):
    "a file's entry typed as a directory"
    e, an = v.rootfile(1)
    v.img[e + 1] = 2

def dirfile(v):
    "a directory's entry typed as a file"
    v.img[v.entry(5, v.dirs[0][1]) + 1] = 0xFD

def dirup(v):
    "a subdirectory's entry points back at the root"
    p32(v.img, v.entry(5, v.dirs[0][1]) + 2, 5)

def shared(v):
    "two files on the same data blocks"
    (e0, a0), (e1, a1) = v.rootfile(0), v.rootfile(1)
    p32(v.img, v.anode(a1) + 4, u32(v.img, v.anode(a0) + 4))

def anodezero(v):
    "a file's anode names no anode block (past the index)"
    e, an = v.rootfile(0)
    p32(v.img, e + 2, 0x00FF0000 if v.c.split else 0x00FFFF00)

def fileloop(v):
    "a file's anode chain loops"
    e, an = v.rootfile(0)
    p32(v.img, v.anode(an) + 8, an)

def bmfree(v):
    "the main bitmap marks every block free"
    for _, n in v.c.bitmap_blocks():
        o = v.off + n * 512
        v.img[o + 12:o + v.c.blksz] = b"\xff" * (v.c.blksz - 12)

def bmindex(v):
    "garbage in an unused bitmap index entry of the rootblock"
    p32(v.img, v.off + 2 * 512 + 0x60 + 4 * 4, 0xDEADBEEF)

def rootgone(v):
    "the rootblock is gone"
    v.img[v.off + 1024:v.off + 1536] = bytes(512)

def rootres(v):
    "the rootblock names an impossible end of the reserved area"
    p32(v.img, v.off + 1024 + 0x34, 0x7FFFFFF0)

def extgone(v):
    "the rootblock extension is gone"
    o = v.off + v.c.extension * 512
    v.img[o:o + 512] = bytes(512)

def exttobedone(v):
    "the note of an unfinished delete names an anode that cannot be read"
    o = v.off + v.c.extension * 512                 # tobedone: operation id, argument1..3
    p32(v.img, o + 28, 1)
    p32(v.img, o + 32, 0x00FFFF00)


CASES = [none, dirloop, pastdisk, hugeextent, oddentry, longfile, resdata, abtwice, ibnoid,
         abnoid, dbnoid, dbparent, dbanode, commentpast, chainpast, shortentry, filedir,
         dirfile, dirup, shared, anodezero, fileloop, bmfree, bmindex, rootgone, rootres,
         extgone, exttobedone]


def make():
    os.makedirs(OUT, exist_ok=True)
    src = open(SRC, "rb").read()
    for f in CASES:
        img = bytearray(src)
        f(Vol(img))
        open(os.path.join(OUT, f.__name__ + ".hdf"), "wb").write(img)
    print("pfscorpus: %d images in %s" % (len(CASES), OUT))


def pristine():
    v = Vol(bytearray(open(SRC, "rb").read()))
    return {full.lower(): hashlib.sha1(v.c.cat(full)).hexdigest() for full, _, _ in v.c.files}


def salvage(b, fz):
    """mount fz0:, list every directory, read every file -> (mount result,
    {path: sha1 of what was read without an error}, notes)"""
    S = fz.S
    r = b.call("vfs_mount", A0=fz.DEV, A1=fz.NAME)["D0"]
    if r != 0:
        return r, {}, []
    got, notes, todo, ndirs = {}, [], ["fz0:"], 0
    while todo and ndirs < 2000:
        d = todo.pop()
        ndirs += 1
        fd = b.call("vfs_open", A0=b.path(d), D0=fz.FO_DIR)["D0"]
        if fd < 0:
            notes.append("%s: open %d" % (d, fd)); continue
        for _ in range(256):
            n = b.call("sys_readdir", D0=fd, A0=fz.DIRBUF, D1=fz.DIRBUF_SZ)["D0"]
            if n <= 0:
                if n < 0: notes.append("%s: readdir %d" % (d, n))
                break
            rec, o = b.mem.r_block(fz.DIRBUF, n), 0
            while o + 44 <= n:
                ln, typ = struct.unpack_from(">HH", rec, o)
                no, nl = struct.unpack_from(">HH", rec, o + 40)
                name = bytes(rec[o + no:o + no + nl]).decode("latin-1") if no else ""
                o += ln
                if ln < 44: break
                if not name or "/" in name or name in (".", ".."):
                    continue
                full = d + ("" if d.endswith(":") else "/") + name
                if typ == S("VT_DIR"):
                    if len(full) < 300: todo.append(full)
                    continue
                f = b.call("vfs_open", A0=b.path(full), D0=fz.FO_READ)["D0"]
                if f < 0:
                    notes.append("%s: open %d" % (full, f)); continue
                h, bad = hashlib.sha1(), 0
                for _ in range(4096):
                    k = b.call("vfs_fread", D0=f, A0=fz.FILEBUF, D1=fz.FILEBUF_SZ)["D0"]
                    if k <= 0:
                        bad = k
                        break
                    h.update(bytes(b.mem.r_block(fz.FILEBUF, k)))
                b.call("vfs_close", D0=f)
                if bad < 0:
                    notes.append("%s: read %d" % (full, bad))
                else:
                    got["/" + full[4:].lower()] = h.hexdigest()
        b.call("vfs_close", D0=fd)
    b.call("vfs_umount_name", A0=fz.NAME)
    return 0, got, notes


# every file read ("bad NAME" for one Type fails on), then the repair
KS_SCRIPT = """failat 21
echo "read" >df0:log
copy df0:c/type ram:
dir PDH0: all >NIL:
echo "dir rc $RC" >>df0:log
list PDH0: all files lformat "ram:type *\"%p%n*\" >NIL:*Nif warn*Necho *\"bad %p%n*\"*Nendif" >ram:types
execute ram:types >>df0:log
echo "list rc $RC" >>df0:log
echo "repair" >>df0:log
pfsdoctor PDH0: REPAIR NONINTERACTIVE >>df0:log
echo "repair rc $RC" >>df0:log
dir PDH0: all >NIL:
echo "dir rc $RC" >>df0:log
wait 5
echo "done" >df0:result
"""

# one file of the root copied to the boot floppy (%s: its name)
PROBE_SCRIPT = """failat 21
list "PDH0:%s" lformat "size %%l" >df0:log
copy "PDH0:%s" df0:probe
echo "copy rc $RC" >>df0:log
wait 5
echo "done" >df0:result
"""


def probe(names):
    """the handler alone on the largest file of the root, the one the file
    damages bend: its return code, and the bytes it gave against the
    undamaged file's"""
    import shutil
    import pfsks
    v = Vol(bytearray(open(SRC, "rb").read()))
    e, _ = v.rootfile(0)
    name = bytes(v.img[e + 18:e + 18 + v.img[e + 17]]).decode("latin-1")
    good = v.c.cat("/" + name)
    for n in names:
        hdf = os.path.abspath(os.path.join(OUT, n + ".run.hdf"))
        shutil.copy(os.path.join(OUT, n + ".hdf"), hdf)
        adf = pfsks.boot_disk(PROBE_SCRIPT % (name, name))
        pfsks.run(hdf, adf, cancel=True)
        log, got = "", None
        try:
            log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
            got = pfsks.rb.floppy(adf, "--extract", "probe")
        except Exception:
            pass                            # (no copy: no file to bring back)
        rc = [l for l in log.splitlines() if " rc " in l or l.startswith("size")]
        what = "no file" if got is None else "the right bytes" if got == good else \
            "%d bytes, %d of them the file's start (the file has %d)" % (
                len(got), next((i for i, (a, b) in enumerate(zip(got, good)) if a != b), min(len(got), len(good))), len(good))
        print("%-12s %s: %s; %s" % (n, name, " ".join(rc), what), flush=True)
        os.remove(hdf)


def doctor(tool, names):
    import shutil
    import pfsks
    os.environ["PFS_FAST"] = "1"
    want = pristine()
    for f in CASES:
        if names and f.__name__ not in names:
            continue
        hdf = os.path.abspath(os.path.join(OUT, f.__name__ + ".run.hdf"))
        shutil.copy(os.path.join(OUT, f.__name__ + ".hdf"), hdf)
        adf = pfsks.boot_disk(KS_SCRIPT, tool)
        done = pfsks.run(hdf, adf, cancel=True)
        if not done and os.path.exists(os.path.join(pfsks.OUT, "hung.png")):     # the screen it stopped at
            os.replace(os.path.join(pfsks.OUT, "hung.png"), os.path.join(OUT, f.__name__ + ".hung.png"))
        try:
            log = pfsks.rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
        except Exception:
            log = ""
        open(os.path.join(OUT, f.__name__ + ".log"), "w").write(log)
        head = log.split("repair")[0]
        unread = head.count("\nbad ")
        rcs = " ".join(l.lstrip(".").split(" rc ")[0][:1] + l.split(" rc ")[1] for l in log.splitlines() if " rc " in l)
        img = open(hdf, "rb").read()
        try:
            c = pfscheck.Check(img[pfscheck.rdb_offset(img):])
            errs = c.run()
            saved = sum(1 for full, _, _ in c.files
                        if want.get(full.lower()) == hashlib.sha1(c.cat(full) or b"").hexdigest())
            after = "saved %3d  left %d findings" % (saved, len(errs))
        except Exception as e:
            after = "not checkable after (%s)" % str(e)[:40]
        print("%-12s %-8s unread %3d  rc %-14s %s" % (
            f.__name__, "ran" if done else "HUNG", unread, rcs, after), flush=True)
        os.remove(hdf)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "make":
        make()
    elif cmd == "doctor":
        doctor(sys.argv[2], sys.argv[3:])
    elif cmd == "probe":
        probe(sys.argv[2:])
    elif cmd == "list":
        for f in CASES:
            print("%-12s %s" % (f.__name__, f.__doc__ or "the volume as it is"))
    else:
        sys.exit(__doc__)
