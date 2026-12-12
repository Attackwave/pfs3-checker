#!/usr/bin/env python3
"""Another PFS3 handler in a hard disk image's RDB.

    python3 lib/pfsaio.py IN.hdf OUT.hdf HANDLER

The image's first filesystem header block (FSHD) keeps its place and its
settings; its load segment chain is written anew from HANDLER (an Amiga
load file), and fhb_Version is taken from the file's "$VER: ... N.M".
The partitions are not touched: the reference Kickstart then mounts them
with that handler, which is how a volume is shown to another PFS3 than
the one images/pfs.hdf carries (lib/pfsks.py and lib/mkpfs.py
take the image through PFS_HDF).
"""
import re, struct, sys

END = 0xFFFFFFFF
DATA = 512 - 20                             # a load segment block's payload


def u32(d, o): return struct.unpack_from(">I", d, o)[0]
def p32(d, o, v): struct.pack_into(">I", d, o, v)


def rdb_sum(d, blk):
    """An RDB block's checksum (offset 8): its SummedLongs add up to 0."""
    o = blk * 512
    n = u32(d, o + 4)
    p32(d, o + 8, 0)
    p32(d, o + 8, -sum(struct.unpack_from(">%dI" % n, d, o)) & 0xFFFFFFFF)


def put_handler(d, handler):
    """d = the image (bytearray, changed in place) -> (blocks, version)"""
    assert d[:4] == b"RDSK", "no RDB in block 0"
    fshd = u32(d, 32)
    assert fshd != END and d[fshd * 512:fshd * 512 + 4] == b"FSHD", "no filesystem header"
    old, b = set(), u32(d, fshd * 512 + 72)
    first = b if b != END else fshd + 1     # (a header without a handler yet)
    while b != END:
        assert d[b * 512:b * 512 + 4] == b"LSEG" and b not in old, "broken segment chain"
        old.add(b)
        b = u32(d, b * 512 + 16)
    handler += bytes(-len(handler) % 4)
    n = -(-len(handler) // DATA)
    limit = min(u32(d, 132) + 1, u32(d, 136) * u32(d, 144))    # rdb_RDBBlocksHi, the first cylinder
    new = [b for b in range(first, limit)   # its own old blocks, then empty ones
           if b in old or not any(d[b * 512:b * 512 + 512])][:n]
    assert len(new) == n, "the RDB area has %d blocks for the handler's %d" % (len(new), n)
    for b in old:
        d[b * 512:b * 512 + 512] = bytes(512)
    for i, b in enumerate(new):
        part = handler[i * DATA:(i + 1) * DATA]
        blk = struct.pack(">4sIiII", b"LSEG", (20 + len(part)) // 4, 0, 7,
                          new[i + 1] if i + 1 < n else END) + part
        d[b * 512:b * 512 + 512] = blk + bytes(512 - len(blk))
        rdb_sum(d, b)
    m = re.search(rb"\$VER: [^\0\n]*? (\d+)\.(\d+)", handler)
    ver = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    p32(d, fshd * 512 + 72, new[0])         # fhb_SegListBlocks
    p32(d, fshd * 512 + 36, ver[0] << 16 | ver[1])
    rdb_sum(d, fshd)
    p32(d, 152, max(u32(d, 152), new[-1]))  # rdb_HighRDSKBlock
    rdb_sum(d, 0)
    return n, ver


def new_disk(handler, cyls=65, heads=4, secs=63, rdb_cyls=2, name=b"PDH0", dostype=0x50465303):
    """-> a hard disk image (bytearray) with an RDB: one partition over
    all cylinders behind the RDB's, not formatted, and the handler in
    the filesystem header blocks. Block 0 RDSK, 1 PART, 2 FSHD, then the
    handler's segments."""
    d = bytearray(cyls * heads * secs * 512)
    def block(n, ident, longs, text=()):
        o = n * 512
        d[o:o + 4] = ident
        for i, v in {1: 64, **longs}.items():
            p32(d, o + 4 * i, v)
        for at, t in text:
            d[o + at:o + at + len(t)] = t
        rdb_sum(d, n)
    cylblocks = heads * secs
    block(0, b"RDSK", {3: 7, 4: 512, 5: 7, 6: END, 7: 1, 8: 2, 9: END,           # host id, block size, flags, lists
                       16: cyls, 17: secs, 18: heads, 19: 1, 20: cyls, 24: cyls, 25: cyls, 26: 3,
                       33: rdb_cyls * cylblocks - 1, 34: rdb_cyls, 35: cyls - 1, 36: cylblocks, 38: 2},
          [(160, b"PFS3CHK\0"), (168, b"TEST IMAGE\0")])
    block(1, b"PART", {3: 7, 4: END,
                       32: 16, 33: 128, 35: heads, 36: 1, 37: secs, 38: 2, 41: rdb_cyls, 42: cyls - 1, 43: 30,
                       45: 0xFFFFFF, 46: 0x7FFFFFFE, 48: dostype},
          [(36, bytes([len(name)]) + name)])
    block(2, b"FSHD", {4: END, 8: dostype, 10: 0x180, 18: END, 19: END})        # patch flags: seglist, globalvec
    put_handler(d, handler)
    return d


def summed(d, o):
    """whether the RDB block at byte o adds up: its SummedLongs (5 .. 128) to 0"""
    n = u32(d, o + 4)
    return 5 <= n <= 128 and o + 4 * n <= len(d) and sum(struct.unpack_from(">%dI" % n, d, o)) & 0xFFFFFFFF == 0


def handlers(d):
    """every filesystem header of the RDB in list order ->
    [(block, dostype, (version, revision), the handler's bytes or None when
    its segment chain is broken)]"""
    out, b, seen = [], u32(d, 32), set()
    while b != END and b not in seen and d[b * 512:b * 512 + 4] == b"FSHD":
        seen.add(b)
        o = b * 512
        data, seg, ok, walked = b"", u32(d, o + 72), summed(d, o), set()
        while seg != END:
            so = seg * 512
            if seg in walked or d[so:so + 4] != b"LSEG" or not summed(d, so):
                ok = False
                break
            walked.add(seg)
            data += bytes(d[so + 20:so + u32(d, so + 4) * 4])
            seg = u32(d, so + 16)
        v = u32(d, o + 36)
        out.append((b, u32(d, o + 32), (v >> 16, v & 0xFFFF), data if ok else None))
        b = u32(d, o + 16)
    return out


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    img = bytearray(open(sys.argv[1], "rb").read())
    n, ver = put_handler(img, open(sys.argv[3], "rb").read())
    open(sys.argv[2], "wb").write(img)
    print("pfsaio: %d segment blocks, version %d.%d" % (n, *ver))
