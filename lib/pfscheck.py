#!/usr/bin/env python3
"""Check a PFS3 partition on the host, independent of any handler.

    python3 lib/pfscheck.py image.hdf [--offset BYTES] [-v]
    python3 lib/pfscheck.py image.hdf --cat /path/file > out

Checks: rootblock, the reserved bitmap against every reserved block the
structures reach (root extension, bitmap index and bitmap blocks, anode
index and anode blocks, directory blocks, deldir blocks), the anode chains
of every file and directory, and that the main bitmap marks exactly the
data blocks the files use. The free counts in the rootblock must match the
bitmaps.

Layout after pfs3aio (blocks.h, allocation.c, anodes.c, directory.c): block
numbers are blocks from the partition start (512 bytes, or 1024, 2048,
4096 where the partition table says so); a reserved block is
reserved_blksize / that many blocks (the rootblock's rblkcluster is the size of
the rootblock WITH its reserved bitmap: the same on a small volume, a
multiple on a large one); the reserved bitmap sits behind the rootblock; data blocks start at lastreserved + 1, each main bitmap
block covers (reserved_blksize/4 - 3) * 32 of them; bit 31 of a longword is
its lowest block; 1 = free.

--offset selects a partition inside a larger image (an RDB hard disk);
without it the whole file is the partition, and with an RDB the first
partition is used.
"""
import struct, sys

def u32(b, o): return struct.unpack_from(">I", b, o)[0]
def u16(b, o): return struct.unpack_from(">H", b, o)[0]

def load(path):
    """The image, mapped: a large one is read only where it is looked at."""
    import mmap
    with open(path, "rb") as f:
        return mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)

def part_block(d):
    """the byte offset of the RDB's first partition block, or -1: the
    RDSK block is one of the first 16, its rdb_PartitionList names it"""
    for b in range(16):
        if d[b * 512:b * 512 + 4] == b"RDSK":
            p = u32(d, b * 512 + 28)
            return p * 512 if p != 0xFFFFFFFF and d[p * 512:p * 512 + 4] == b"PART" else -1
    return -1

def rdb_offset(d):
    i = part_block(d)
    if i < 0: return 0
    env = i + 128
    heads, spt, low = (u32(d, env + o) for o in (12, 20, 36))
    return low * heads * spt * 512

def root_at(img, bs):
    """the rootblock of a volume with blocks of bs bytes (block 2), or None"""
    rb = bytes(img[2 * bs:2 * bs + 512])
    return rb if rb[:3] in (b"PFS", b"PDS") and u16(rb, 0x40) >= max(bs, 1024) else None


class Check:
    def __init__(self, img, bs=None):
        """bs: the volume's block size in bytes (the partition table's
        de_SizeBlock * 4 * de_SectorPerBlock); not given, the first of 512,
        1024, 2048, 4096 with a rootblock at its block 2. Every block
        number on the volume counts such blocks; only the rootblock's
        disk size counts 512-byte sectors."""
        self.img, self.err = img, []
        self.bs = bs or next((b for b in (512, 1024, 2048, 4096) if root_at(img, b)), 512)
        rb = root_at(img, self.bs)
        if rb is None:
            raise ValueError("no PFS rootblock")
        self.options = u32(rb, 4)
        self.datestamp = u32(rb, 8)
        self.lastres, self.firstres = u32(rb, 0x34), u32(rb, 0x38)
        self.resfree = u32(rb, 0x3C)
        self.blksz, self.rootcluster = u16(rb, 0x40), u16(rb, 0x42)
        self.cluster = self.blksz // self.bs       # blocks per reserved block
        self.blocksfree, self.alwaysfree = u32(rb, 0x44), u32(rb, 0x48)
        self.disksize, self.extension = u32(rb, 0x54) // (self.bs // 512), u32(rb, 0x58)
        self.split = bool(self.options & 2)
        self.super = bool(self.options & 128)
        self.lpb = self.blksz // 4 - 3            # longwords per bitmap block
        self.ipb = (self.blksz - 12) // 4          # index pointers per block
        self.apb = (self.blksz - 16) // 12         # anodes per block
        self.bmindex = [u32(rb, 0x60 + 4 * i) for i in range(5 if not self.super else 104)]
        self.idxblocks = [u32(rb, 0x74 + 4 * i) for i in range(99)] if not self.super else []
        # the reserved bitmap, behind the rootblock, to the end of the root cluster
        self.resbits = bytes(self.img[2 * self.bs + 512 + 12:(2 + self.rootcluster) * self.bs])
        self.numres = (self.lastres - self.firstres + 1) // self.cluster
        self.resused = set()                       # reserved block numbers reached
        self.dataused = set()                      # data sectors reached
        self.files = []
        self.entries = []                          # (directory, type, anode, name, link field)
        ex = bytes(self.img[self.extension * self.bs:self.extension * self.bs + 512]) if self.extension else b""
        self.superindex = [u32(ex, 64 + 4 * k) for k in range(16)] if ex[:2] == b"EX" else [0] * 16
        self.limit = self.disksize or 1 << 32      # block numbers end here
        self.dirs = set()                          # directory anodes walked

    def block(self, n, kind=None):
        if not (self.firstres <= n <= self.lastres):
            self.err.append("reserved block %d outside the reserved area" % n)
            return None
        if (n - self.firstres) % self.cluster:
            self.err.append("reserved block %d is not cluster aligned" % n)
        self.resused.add(n)
        b = bytes(self.img[n * self.bs:n * self.bs + self.blksz])
        if kind and b[:2] != kind:
            self.err.append("block %d: id %r, expected %r" % (n, b[:2], kind))
            return None
        return b

    # --- anodes -----------------------------------------------------------
    def index_block(self, seq):
        if self.super:
            # superblock k (rootblock extension, superindex[k] at 64) holds
            # the index blocks k*ipb .. k*ipb+ipb-1
            k, i = divmod(seq, self.ipb)
            if k >= 16 or not self.superindex[k]: return None
            sb = self.block(self.superindex[k], b"SB")
            if sb is None: return None
            if u32(sb, 8) != k:
                self.err.append("superblock %d: seqnr %d, expected %d" % (self.superindex[k], u32(sb, 8), k))
            ib = u32(sb, 12 + 4 * i)
            return self.block(ib, b"IB") if ib else None
        if seq >= len(self.idxblocks) or not self.idxblocks[seq]: return None
        return self.block(self.idxblocks[seq], b"IB")

    def anode(self, nr):
        if self.split: seq, off = nr >> 16, nr & 0xFFFF
        else: seq, off = divmod(nr, self.apb)
        ib = self.index_block(seq // self.ipb)
        if ib is None: return None
        ablk = u32(ib, 12 + 4 * (seq % self.ipb))
        if not ablk: return None
        ab = self.block(ablk, b"AB")
        if ab is None: return None
        o = 16 + 12 * off
        return u32(ab, o), u32(ab, o + 4), u32(ab, o + 8)   # clustersize, blocknr, next

    def chain(self, nr, what):
        """Every (clustersize, blocknr) of an anode chain, loops refused."""
        seen, out = set(), []
        while nr:
            if nr in seen:
                self.err.append("%s: anode chain loops at %d" % (what, nr)); break
            seen.add(nr)
            at = nr
            if nr in self.anused and not what.startswith("deldir"):
                self.err.append("%s: anode %d also in a deldir slot" % (what, nr))
            self.anlive.add(nr)
            a = self.anode(nr)
            if a is None:
                self.err.append("%s: anode %d unreadable" % (what, nr)); break
            cs, blk, nr = a
            if cs and (cs > self.limit or blk + cs > self.limit):       # (an extent of 4 billion blocks is not walked)
                self.err.append("%s: anode %d names %d blocks from %d, past the disk" % (what, at, cs, blk)); break
            if cs: out.append((cs, blk))
        return out

    # --- the tree ---------------------------------------------------------
    def walk_dir(self, anodenr, path, parent=0):
        if anodenr in self.dirs:
            self.err.append("%s: directory anode %d is reached twice" % (path or "/", anodenr)); return
        self.dirs.add(anodenr)
        entries = []
        for cs, blk in self.chain(anodenr, path or "/"):
            for i in range(cs):
                n = blk + i * self.cluster
                db = self.block(n, b"DB")
                if db is None: continue
                if u32(db, 12) != anodenr:
                    self.err.append("%s: dirblock %d belongs to anode %d, not %d" % (path or "/", n, u32(db, 12), anodenr))
                if u32(db, 16) != parent:
                    self.err.append("%s: dirblock %d names parent %d, not %d" % (path or "/", n, u32(db, 16), parent))
                o = 20
                while o < self.blksz and db[o]:
                    size = db[o]
                    if size < 18 or o + size > self.blksz:
                        self.err.append("%s: dirblock %d entry at %d has size %d" % (path or "/", n, o, size)); break
                    typ = struct.unpack_from(">b", db, o + 1)[0]
                    an, fsize, nlen = u32(db, o + 2), u32(db, o + 6), db[o + 17]
                    name = db[o + 18:o + 18 + nlen].decode("latin-1")
                    need = 18 + nlen + 1 + (db[o + 18 + nlen] if 18 + nlen < size else 0)
                    if not need <= size <= need + 21:      # name, comment, at most 20 bytes of extra fields, a pad
                        self.err.append("%s: dirblock %d entry %r has size %d for %d bytes of name and comment" % (path or "/", n, name, size, need))
                    entries.append((typ, an, fsize, name))
                    self.entries.append((anodenr, typ, an, name, self.link_field(db[o:o + size])))
                    o += size
        for typ, an, fsize, name in entries:
            full = path + "/" + name
            if typ == 2:
                self.walk_dir(an, full, anodenr)
            elif typ in (-3, 3):                # a file, a soft link (its target in a data block)
                extents = self.chain(an, full)
                blocks = sum(cs for cs, _ in extents)
                if blocks * self.bs < fsize:
                    self.err.append("%s: %d blocks for %d bytes" % (full, blocks, fsize))
                for cs, blk in extents:
                    for s in range(blk, blk + cs):
                        if s <= self.lastres or s >= self.disksize:
                            self.err.append("%s: data block %d outside the data area" % (full, s))
                        elif s in self.dataused:
                            self.err.append("%s: data block %d used twice" % (full, s))
                        self.dataused.add(s)
                self.files.append((full, an, fsize))
            # hard links (4, -4): the entry's anode is a link node, no data

    def link_field(self, e):
        """The link field of an entry's extra fields (0 when not stored)."""
        if not self.options & 4 or len(e) < 20: return 0
        flags = u16(e, len(e) - 2)
        o, hi, lo = len(e) - 2, 0, 0
        if flags & 1: o -= 2; hi = u16(e, o)
        if flags & 2: o -= 2; lo = u16(e, o)
        return hi << 16 | lo

    def check_links(self):
        """Every hard link: its node names its directory, its object is in
        the directory the node names, and the object's list holds it."""
        by = {(d, an): (typ, name, link) for d, typ, an, name, link in self.entries}
        for d, typ, an, name, link in self.entries:
            if typ not in (4, -4): continue
            node = self.anode(an)
            if node is None:
                self.err.append("link %s: node %d unreadable" % (name, an)); continue
            objdir, linkdir, _ = node
            if linkdir != d:
                self.err.append("link %s: node names directory %d, it is in %d" % (name, linkdir, d))
            obj = by.get((objdir, link))
            if obj is None:
                self.err.append("link %s: object %d not in directory %d" % (name, link, objdir)); continue
            n, seen = obj[2], 0
            while n and n != an and seen < 10000:
                nd = self.anode(n); n = nd[2] if nd else 0; seen += 1
            if n != an:
                self.err.append("link %s: not in its object's list" % name)

    # --- the bitmaps ------------------------------------------------------
    def bitmap_blocks(self):
        out = []
        for i, mi in enumerate(self.bmindex):
            if not mi: continue
            b = self.block(mi, b"MI")
            if b is None: continue
            for j in range(self.ipb):
                bm = u32(b, 12 + 4 * j)
                if bm: out.append((i * self.ipb + j, bm))
        return out

    def check_main_bitmap(self):
        start = self.lastres + 1
        free = 0
        words = {(s - start) // 32 for s in self.dataused}   # longwords with a used block
        end = self.disksize or (1 << 32)
        for seq, bm in self.bitmap_blocks():
            b = self.block(bm, b"BM")
            if b is None: continue
            if u32(b, 8) != seq:
                self.err.append("bitmap block %d: seqnr %d, expected %d" % (bm, u32(b, 8), seq))
            for l in range(self.lpb):
                w = u32(b, 12 + 4 * l)
                widx = seq * self.lpb + l
                if w == 0xFFFFFFFF and widx not in words and start + widx * 32 + 32 <= end:
                    free += 32                     # all free, none used: the common case
                    continue
                for bit in range(32):
                    s = start + (seq * self.lpb + l) * 32 + bit
                    if s >= self.disksize: break
                    isfree = (w >> (31 - bit)) & 1
                    free += isfree
                    if isfree and s in self.dataused:
                        self.err.append("data block %d is in use but marked free" % s)
                    elif not isfree and s not in self.dataused:
                        self.err.append("data block %d is marked used but nothing uses it" % s)
        if free != self.blocksfree:
            self.err.append("rootblock says %d free data blocks, the bitmap %d" % (self.blocksfree, free))

    def check_reserved_bitmap(self):
        free = 0
        if self.numres > len(self.resbits) * 8:
            self.err.append("rootblock names %d reserved blocks, its bitmap has room for %d" % (self.numres, len(self.resbits) * 8))
        for t in range(min(self.numres, len(self.resbits) * 8)):
            n = self.firstres + t * self.cluster
            isfree = (self.resbits[t // 8] >> (7 - t % 8)) & 1
            free += isfree
            if isfree and n in self.resused:
                self.err.append("reserved block %d is in use but marked free" % n)
        if free != self.resfree:
            self.err.append("rootblock says %d free reserved blocks, the bitmap %d" % (self.resfree, free))

    def check_deldir(self, db, seq):
        """A deldir block's slots: each file's anodes its own, in no other
        slot (the tree's are checked against them in chain())."""
        if u32(db, 8) != seq:
            self.err.append("deldir block %d: seqnr %d" % (seq, u32(db, 8)))
        for k in range(31):
            o = 32 + 32 * k
            an = u32(db, o)
            if not an: continue
            name = db[o + 15:o + 15 + min(db[o + 14], 15)].decode("latin-1")
            what = "deldir slot %d (%s)" % (seq * 31 + k, name)
            self.anlive = set()
            self.chain(an, what)
            for nr in self.anlive:
                if nr in self.anused:
                    self.err.append("%s: anode %d in another slot too" % (what, nr))
            self.anused |= self.anlive
            self.deleted.append((name, an, u32(db, o + 4)))
        self.anlive = set()

    def run(self):
        self.resused.add(2)
        self.anused, self.anlive, self.deleted = set(), set(), []
        if self.extension:
            ex = self.block(self.extension, b"EX")
            if ex is not None and u32(ex, 28):
                self.err.append("the extension notes an unfinished operation %d" % u32(ex, 28))
            if ex is not None and self.options & 8:      # MODE_DELDIR
                for i in range(min(u16(ex, 0x36), 32)):
                    dd = u32(ex, 0x90 + 4 * i)
                    db = self.block(dd, b"DD") if dd else None
                    if db is not None:
                        self.check_deldir(db, i)
        self.walk_dir(5, "")
        self.check_links()
        self.check_main_bitmap()
        self.check_reserved_bitmap()
        return self.err

    def cat(self, path):
        for full, an, fsize in self.files:
            if full.lower() == path.lower():
                out = b""
                for cs, blk in self.chain(an, full):
                    out += bytes(self.img[blk * self.bs:(blk + cs) * self.bs])
                return out[:fsize]
        return None

def main():
    args = sys.argv[1:]
    verbose = "-v" in args
    cat = args[args.index("--cat") + 1] if "--cat" in args else None
    off = int(args[args.index("--offset") + 1]) if "--offset" in args else None
    path = [a for a in args if not a.startswith("-") and a not in (cat, str(off))][0]
    d = load(path)
    if off is None: off = rdb_offset(d)
    c = Check(memoryview(d)[off:] if off else d)
    errs = c.run()
    if cat:
        data = c.cat(cat)
        if data is None: sys.exit(2)
        sys.stdout.buffer.write(data); return
    for e in errs: print("ERROR " + e)
    if verbose or not errs:
        print("%s: %d files, %d/%d data blocks free, %d/%d reserved blocks free%s"
              % (path, len(c.files), c.blocksfree, c.disksize - c.lastres - 1, c.resfree, c.numres,
                 "" if not errs else ", %d errors" % len(errs)))
    sys.exit(1 if errs else 0)

if __name__ == "__main__":
    main()
