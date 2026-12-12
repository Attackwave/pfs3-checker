#!/usr/bin/env python3
"""A PFS3 handler packet by packet: every DOS packet it answers, sent
directly, each answer against what AmigaDOS specifies.

    python3 lib/pfspkt.py TOOLDIR [HANDLER] [--only ch1,ch3] [--json FILE]

TOOLDIR holds pfsformat and pfsdoctor; HANDLER (a file name in TOOLDIR,
pfs3aio by default) goes into the RDB of a copy of PFS_HDF
(images/pfs.hdf). Kickstart boots a floppy, pfsformat makes PDH0:
anew, and amiga/src/pkt.s runs one script per chapter (CHAPTERS below)
on PDH0:. pfsdoctor and lib/pfscheck.py check the volume afterwards.

A check's verdict:

  PASS   the answer is the expected one
  FAIL   it is not
  UNSUP  the handler does not know the packet (ERROR_ACTION_NOT_KNOWN)
  INFO   nothing is specified; the answer is recorded
  NORUN  the script did not get there (the chapter stopped: a crash, a hang)

Scripts, pkt and the logs travel on a second disk (an FFS image made and
read with amitools' xdftool); the logs stay in work/pfspkt/.
"""
import json, os, struct, subprocess, sys, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
os.environ.setdefault("BENCH_TAG", "pkt")
import pfsks, pfscheck, pfsaio

SRC = os.environ.get("PFS_HDF", os.path.join("images", "pfs.hdf"))
OUT = os.path.join("work", "pfspkt")

# dos/dosextens.h, and the handler's own (struct.h)
A = dict(
    NIL=0, DIE=5, CURRENT_VOLUME=7, LOCATE_OBJECT=8, RENAME_DISK=9, FREE_LOCK=15,
    DELETE_OBJECT=16, RENAME_OBJECT=17, MORE_CACHE=18, COPY_DIR=19, SET_PROTECT=21,
    CREATE_DIR=22, EXAMINE_OBJECT=23, EXAMINE_NEXT=24, DISK_INFO=25, INFO=26, FLUSH=27,
    SET_COMMENT=28, PARENT=29, INHIBIT=31, SET_DATE=34, SAME_LOCK=40, READ=82, WRITE=87,
    FINDUPDATE=1004, FINDINPUT=1005, FINDOUTPUT=1006, END=1007, SEEK=1008, FORMAT=1020,
    MAKE_LINK=1021, SET_FILE_SIZE=1022, WRITE_PROTECT=1023, READ_LINK=1024,
    FH_FROM_LOCK=1026, IS_FILESYSTEM=1027, CHANGE_MODE=1028, COPY_DIR_FH=1030,
    PARENT_FH=1031, EXAMINE_ALL=1033, EXAMINE_FH=1034, EXAMINE_ALL_END=1035,
    SET_OWNER=1036, LOCK_RECORD=2008, FREE_RECORD=2009, ADD_NOTIFY=4097,
    REMOVE_NOTIFY=4098, SERIALIZE_DISK=4200,
    SLEEP=2200, IS_PFS2=2211, SET_DELDIR=2221, SET_FNSIZE=2222, KILL_EMPTY=3000,
    CHANGE_FILE_POSITION64=8001, GET_FILE_POSITION64=8002, CHANGE_FILE_SIZE64=8003,
    GET_FILE_SIZE64=8004, SEEK64=26400, SET_FILE_SIZE64=26401, UNKNOWN=9999)
# every packet the handler's source dispatches and no chapter sends, with the reason
NOT_SENT = {
    "DIE": "ends the handler; nothing after it could run",
    "FORMAT": "sent by pfsformat (tools chapter)",
    "SERIALIZE_DISK": "answered as not known by design",
    "SLEEP, UPDATE_ANODE, REMOVE_DIRENTRY, KILL_EMPTY": "private repair packets; a wrong argument damages the volume",
    "CREATE_ROLLOVER, SET_ROLLOVER, ADD_IDLE_SIGNAL": "private; no specification to test against",
    "SET_DELDIR, SET_FNSIZE, SET_LARGEFILE": "sent by setdeldir, setfnsize, setlargefile (tools chapter)",
    "the 64 bit packets": "only the large file handlers answer them; needs a volume over 4 GB",
    "READ_RETURN, WRITE_RETURN, TIMER, DISK_CHANGE, EVENT, GET_BLOCK, SET_MAP, WAIT_CHAR, DISK_TYPE":
        "the handler's own replies and device events, not requests",
}
E = {103: "NO_FREE_STORE", 115: "BAD_NUMBER", 202: "OBJECT_IN_USE", 203: "OBJECT_EXISTS",
     204: "DIR_NOT_FOUND", 205: "OBJECT_NOT_FOUND", 209: "ACTION_NOT_KNOWN",
     210: "INVALID_COMPONENT_NAME", 211: "INVALID_LOCK", 212: "OBJECT_WRONG_TYPE",
     213: "DISK_NOT_VALIDATED", 214: "DISK_WRITE_PROTECTED", 215: "RENAME_ACROSS_DEVICES",
     216: "DIRECTORY_NOT_EMPTY", 217: "TOO_MANY_LEVELS", 218: "DEVICE_NOT_MOUNTED",
     219: "SEEK_ERROR", 220: "COMMENT_TOO_BIG", 221: "DISK_FULL", 222: "DELETE_PROTECTED",
     223: "WRITE_PROTECTED", 224: "READ_PROTECTED", 225: "NOT_A_DOS_DISK", 226: "NO_DISK",
     232: "NO_MORE_ENTRIES", 233: "IS_SOFT_LINK", 234: "OBJECT_LINKED", 235: "BAD_HUNK",
     236: "NOT_IMPLEMENTED", 240: "RECORD_NOT_LOCKED", 241: "LOCK_COLLISION",
     242: "LOCK_TIMEOUT", 243: "UNLOCK_ERROR", 303: "BUFFER_OVERFLOW", 305: "NOT_EXECUTABLE"}
SHARED, EXCL = -2, -1
BEG, CUR, END = -1, 0, 1
DEV = "&31"                                 # the device's name: pkt's second argument
FIB, INFO, CTL, MISC = 1, 2, 3, 12          # memory pages for structures
BUF = 16                                    # data: pages 16..63
BUFMAX = 48 * 4096
SKIP = "skipped"                            # a line the script jumped over (pkt's z)


def u32(b, o): return struct.unpack_from(">I", b, o)[0]
def s32(b, o): return struct.unpack_from(">i", b, o)[0]
def u16(b, o): return struct.unpack_from(">H", b, o)[0]


_pat = {}
def pat(seed, n):
    """pkt's fill pattern (x = 5x + 1, bits 16..23)"""
    have = _pat.get(seed, b"")
    if len(have) < n:
        out, x = bytearray(n), seed
        for i in range(n):
            x = (x * 5 + 1) & 0xFFFFFFFF
            out[i] = (x >> 16) & 0xFF
        have = _pat[seed] = bytes(out)
    return have[:n]


def fib(b):
    """a FileInfoBlock as a packet returns it: name and comment are BSTRs"""
    return dict(key=u32(b, 0), type=s32(b, 4), name=b[9:9 + b[8]].decode("latin-1"),
                prot=u32(b, 116), size=u32(b, 124), blocks=u32(b, 128),
                date=(u32(b, 132), u32(b, 136), u32(b, 140)),
                comment=b[145:145 + b[144]].decode("latin-1"), uid=u16(b, 224), gid=u16(b, 226))


def err(n):
    return "%d%s" % (n, " " + E[n] if n in E else "")


class T:
    """One chapter: the script, and for each line pkt prints what it is
    expected to be."""

    def __init__(self, key, title):
        self.key, self.title = key, title
        self.lines, self.exp, self.posts = [], [], []
        self.cur, self.nvar, self.floor, self.q = ("", ""), 0, 0, False
        self.emit("o " + DEV)
        self.exp.append(dict(kind="o", case=self.cur, what="the handler's port (DeviceProc)"))

    def emit(self, line):
        self.lines.append(line)

    def case(self, name, what):
        self.cur, self.nvar = (name, what), self.floor
        self.emit("e case " + name)
        self.exp.append(dict(kind="e", case=self.cur))

    def v(self):
        self.nvar += 1
        assert self.nvar < 60, "out of variables in " + self.cur[0]
        return self.nvar - 1

    def keep(self):
        """the variables so far outlive the case"""
        self.floor = self.nvar

    def name(self, text, k=0):
        assert "\n" not in text and len(text) < 256
        self.emit("s %d %s" % (k, text))
        return "#%d" % k

    # r1: None (recorded), "T" (not 0), "P" (above 0: a length, where below 0 is a failure),
    # "F" (0), a number; r2: None, a number
    # quiet: no row of its own unless it fails (a post() reports); opt: a
    # line the script may jump over
    def p(self, action, *args, var=63, r1=None, r2=None, what="", exact=False, quiet=False, opt=False):
        self.emit(("p %d %d %s" % (var, A[action], " ".join(map(str, args)))).rstrip())
        self.exp.append(dict(kind="p", case=self.cur, action=action, r1=r1, r2=r2, what=what or action,
                             exact=exact or isinstance(r1, int), quiet=quiet or self.q, opt=opt))
        return len(self.exp) - 1

    def dump(self, page, n, check, what, quiet=False, opt=False):
        """check(bytes) -> None (as expected), a text (wrong), ("info", text)"""
        self.emit("d @%d %d" % (page, n))
        self.exp.append(dict(kind="d", case=self.cur, check=check or (lambda b: None), what=what, quiet=quiet or self.q, opt=opt))
        return len(self.exp) - 1

    def sig(self, value, what="", quiet=False):
        """whether the notification signal arrived (and clears it)"""
        self.emit("g 62")
        self.exp.append(dict(kind="g", case=self.cur, value=value, what=what, quiet=quiet))

    def mark(self):
        """where a z goes on"""
        self.emit("e .")
        self.exp.append(dict(kind="e", case=self.cur))

    def try_lock(self, par, name, mode, what, action="LOCATE_OBJECT"):
        """a lock (or CREATE_DIR) that may be refused; unlocked when it was not"""
        args = (par, self.name(name)) + ((mode,) if action == "LOCATE_OBJECT" else ())
        i = self.p(action, *args, var=61, what=what)
        self.emit("z $61")
        self.p("FREE_LOCK", "$61", r1="T", what="unlock", opt=True, quiet=True)
        self.mark()
        return i

    def try_open(self, par, name, mode="FINDINPUT", fh=4, seed=1, n=0, what=None, r1=None, r2=None):
        """an open that may be refused; written (n bytes) and closed when it
        was not -> the open's line"""
        self.emit("w @%d 36 0" % fh)
        i = self.p(mode, "%%%d" % fh, par, self.name(name), var=61, r1=r1, r2=r2, what=what or "open %r" % name)
        self.emit("l 62 @%d 36" % fh)
        self.emit("z $61")
        if n:
            self.emit("f @%d %d %d" % (BUF, seed, n))
            self.p("WRITE", "$62", "@%d" % BUF, n, r1=n, what="write %d bytes" % n, opt=True, quiet=True)
        self.p("END", "$62", r1="T", what="close", opt=True, quiet=True)
        self.mark()
        return i

    def post(self, idx, fn, what):
        """a check over several lines: fn([result, ..]) -> as for dump"""
        self.posts.append((self.cur, idx, fn, what))

    # --- the usual calls ---
    def lock(self, par, name, mode=SHARED, r1="T", r2=None, what=None):
        var = self.v()
        self.p("LOCATE_OBJECT", par, self.name(name), mode, var=var, r1=r1, r2=r2,
               what=what or "lock %r %s" % (name, "shared" if mode == SHARED else "exclusive"))
        self.must(r1, var)
        return "$%d" % var

    def must(self, r1, var):
        """a call that has to work and did not: the script goes on at the
        next case (what follows would use a lock or handle that is none)"""
        if r1 == "T":
            self.emit("z $%d" % var)

    def unlock(self, lock, what="unlock"):
        self.p("FREE_LOCK", lock, r1="T", what=what)

    def mkdir(self, par, name, r1="T", r2=None, what=None):
        var = self.v()
        self.p("CREATE_DIR", par, self.name(name), var=var, r1=r1, r2=r2, what=what or "create directory %r" % name)
        self.must(r1, var)
        return "$%d" % var

    def open(self, par, name, mode="FINDINPUT", fh=4, r1="T", r2=None, what=None):
        """-> the variable with the handle's fh_Arg1 (page fh is the FileHandle)"""
        var = self.v()
        self.emit("w @%d 36 0" % fh)
        self.p(mode, "%%%d" % fh, par, self.name(name), var=60, r1=r1, r2=r2,
               what=what or "open %r %s" % (name, {"FINDINPUT": "old", "FINDOUTPUT": "new", "FINDUPDATE": "read/write"}[mode]))
        self.emit("l %d @%d 36" % (var, fh))
        self.must(r1, 60)
        return "$%d" % var

    def close(self, f, what="close"):
        self.p("END", f, r1="T", what=what)

    def write(self, f, seed, n, r1="len", r2=None, what=None):
        assert n <= BUFMAX
        self.emit("f @%d %d %d" % (BUF, seed, n))
        return self.p("WRITE", f, "@%d" % BUF, n, r1=n if r1 == "len" else r1, r2=r2, what=what or "write %d bytes" % n)

    def read(self, f, n, data=None, r1="len", r2=None, what=None):
        """data: the bytes expected (their count is the result expected)"""
        assert n <= BUFMAX
        want = (len(data) if data is not None else n) if r1 == "len" else r1
        self.p("READ", f, "@%d" % BUF, n, r1=want, r2=r2, what=what or "read %d bytes" % n)
        if data:
            self.emit("c @%d %d" % (BUF, len(data)))
            self.exp.append(dict(kind="c", case=self.cur, crc=zlib.crc32(data), what="the bytes read"))

    def seek(self, f, pos, mode, r1=None, r2=None, what=None, exact=False):
        self.p("SEEK", f, pos, mode, r1=r1, r2=r2, exact=exact,
               what=what or "seek %d from %s" % (pos, {BEG: "the beginning", CUR: "the position", END: "the end"}[mode]))

    def mkfile(self, par, name, seed=1, n=0, fh=4, quiet=False):
        self.q, var = quiet, self.nvar
        f = self.open(par, name, "FINDOUTPUT", fh=fh)
        if n:
            self.write(f, seed, n)
        self.close(f)
        self.q, self.nvar = False, var      # (the handle's variable is free again)

    def examine(self, lock, check, what, action="EXAMINE_OBJECT", r1="T", r2=None):
        self.p(action, lock, "%%%d" % FIB, r1=r1, r2=r2, what=what + ": " + action)
        if check:
            self.dump(FIB, 228, lambda b: check(fib(b)), what)

    def stat(self, par, name, check, what):
        """lock, examine, unlock"""
        l = self.lock(par, name, what="lock %r" % name)
        self.examine(l, check, what)
        self.unlock(l)

    def workdir(self):
        """the chapter's own directory -> a shared lock on it (kept)"""
        l = self.mkdir(0, self.key, what="the chapter's directory")
        self.unlock(l)
        d = self.lock(0, self.key)
        self.keep()
        return d


def want(key, value, also=None):
    """a FileInfoBlock check: field key is value"""
    def check(f):
        if f[key] != value:
            return "%s is %r, expected %r" % (key, f[key], value)
        return also(f) if also else None
    return check


def note(*keys):
    return lambda f: ("info", ", ".join("%s %r" % (k, f[k]) for k in keys))


# --- the chapters --------------------------------------------------------------

def listing(t, lock, n):
    """EXAMINE_OBJECT, then n times EXAMINE_NEXT -> the lines for entries()"""
    t.p("EXAMINE_OBJECT", lock, "%%%d" % FIB, r1="T", what="examine the directory")
    idx = []
    for _ in range(n):
        idx.append(t.p("EXAMINE_NEXT", lock, "%%%d" % FIB, quiet=True))
        idx.append(t.dump(FIB, 228, None, "", quiet=True))
    return idx


def entries(res):
    """-> ({name: FileInfoBlock}, None) or (None, what is wrong)"""
    out, ended = {}, False
    for (r1, r2), b in zip(res[0::2], res[1::2]):
        if not r1:
            if r2 != 232: return None, "the listing ends with %s" % err(r2)
            ended = True
        elif ended: return None, "an entry after the end"
        else:
            f = fib(b)
            if f["name"] in out: return None, "%r listed twice" % f["name"]
            out[f["name"]] = f
    return (out, None) if ended else (None, "no end after %d entries" % len(out))


def same_names(got, expected):
    miss, extra = sorted(set(expected) - set(got)), sorted(set(got) - set(expected))
    if miss or extra:
        return "missing %s, not expected %s" % (miss[:4], extra[:4])


def exall(t, lock, level, size, calls):
    """EXAMINE_ALL until it ends, at most calls times -> the lines for exall_entries()"""
    t.emit("w @%d 0 @0" % MISC)
    idx = [t.dump(MISC, 4, None, "", quiet=True)]
    for o in (0, 4, 8, 12):
        t.emit("w @%d %d 0" % (CTL, o))
    for _ in range(calls):
        idx.append(t.p("EXAMINE_ALL", lock, "@%d" % BUF, size, level, "@%d" % CTL, var=61, quiet=True, opt=True))
        idx.append(t.dump(CTL, 4, None, "", quiet=True, opt=True))
        idx.append(t.dump(BUF, size, None, "", quiet=True, opt=True))
        t.emit("z $61")
    t.mark()
    return idx


def exall_entries(res, level, size):
    base, out = u32(res[0], 0) + BUF * 4096, {}
    for k in range(1, len(res), 3):
        if res[k] is SKIP: break
        (r1, r2), n, buf = res[k], u32(res[k + 1], 0), res[k + 2]
        if not r1 and r2 != 232: return None, "ends with %s" % err(r2)
        def text(ptr):
            q = ptr - base
            return buf[q:buf.index(0, q)].decode("latin-1") if 0 <= q < size and 0 in buf[q:] else "?"
        o = 0
        for i in range(n):
            if not 0 <= o <= size - 8: return None, "an entry outside the buffer"
            e = dict(name=text(u32(buf, o + 4)))
            if level >= 2: e["type"] = s32(buf, o + 8)
            if level >= 3: e["size"] = u32(buf, o + 12)
            if level >= 4: e["prot"] = u32(buf, o + 16)
            if level >= 5: e["date"] = (u32(buf, o + 20), u32(buf, o + 24), u32(buf, o + 28))
            if level >= 6: e["comment"] = text(u32(buf, o + 32)) if u32(buf, o + 32) else ""
            if e["name"] in out: return None, "%r listed twice" % e["name"]
            out[e["name"]] = e
            if i + 1 < n:
                if not u32(buf, o): return None, "%d entries counted, %d linked" % (n, i + 1)
                o = u32(buf, o) - base
        if not r1: return out, None
    return None, "no end after %d calls, %d entries" % ((len(res) - 1) // 3, len(out))


def ch1():
    t = T("ch1", "Volume and handler identity")
    t.case("isfs", "the handler says it is a filesystem")
    t.p("IS_FILESYSTEM", r1="T")
    t.case("unknown", "a packet type nobody defines is refused, not ignored")
    t.p("UNKNOWN", r1="F", r2=209)
    t.case("diskinfo", "ACTION_DISK_INFO fills an InfoData")
    def info(b):
        state, blocks, used, bpb, typ, node = u32(b, 8), u32(b, 12), u32(b, 16), u32(b, 20), b[24:28], u32(b, 28)
        text = "state %d, %d blocks of %d bytes, %d used, type %r" % (state, blocks, bpb, used, typ)
        if state != 82: return "not ID_VALIDATED: " + text
        if not (used <= blocks) or bpb % 512 or not bpb: return "impossible counts: " + text
        if not node: return "no volume node: " + text
        return ("info", text)
    t.p("DISK_INFO", "%%%d" % INFO, r1="T")
    t.dump(INFO, 36, info, "the InfoData")
    t.case("info", "ACTION_INFO by a lock gives the same")
    root = t.lock(0, "", what="lock the root (empty name, no lock)")
    t.p("INFO", root, "%%%d" % INFO, r1="T")
    t.dump(INFO, 36, info, "the InfoData")
    t.case("root", "the root: a directory named as the volume, without a parent")
    t.examine(root, lambda f: None if f["type"] in (1, 2) and f["name"] else "type %d, name %r" % (f["type"], f["name"]),
              "the root's FileInfoBlock")
    t.p("PARENT", root, r1="F", r2=0, what="the root's parent: 0 without an error")
    t.case("curvol", "ACTION_CURRENT_VOLUME names the volume node")
    t.p("CURRENT_VOLUME", 0, r1="T")
    t.case("flush", "ACTION_FLUSH")
    t.p("FLUSH", r1="T")
    t.case("cache", "ACTION_MORE_CACHE adds and removes buffers")
    t.p("MORE_CACHE", 10, r1="T", what="10 more buffers")
    t.p("MORE_CACHE", -10, r1="T", what="10 fewer")
    t.unlock(root)
    return t


def ch2():
    t = T("ch2", "Locks and path names")
    d = t.workdir()
    t.case("setup", "a file and a directory to lock")
    t.mkfile(d, "MiXed", 1, 100)
    t.unlock(t.mkdir(d, "sub"))
    t.mkfile(d, "sub/inner", 2, 10)
    t.mkfile(d, "\xc4pfel", 3, 10)
    t.keep()
    t.case("shared", "two shared locks on one file; an exclusive one is refused meanwhile")
    a, b = t.lock(d, "MiXed"), t.lock(d, "MiXed")
    t.lock(d, "MiXed", EXCL, r1="F", r2=202)
    t.unlock(a); t.unlock(b)
    t.case("exclusive", "an exclusive lock keeps every other lock out")
    a = t.lock(d, "MiXed", EXCL)
    t.lock(d, "MiXed", SHARED, r1="F", r2=202)
    t.lock(d, "MiXed", EXCL, r1="F", r2=202)
    t.unlock(a)
    t.unlock(t.lock(d, "MiXed", EXCL, what="exclusive again after the unlock"))
    t.case("missing", "a name that is not there")
    t.lock(d, "nothere", r1="F", r2=205)
    t.lock(d, "nodir/file", r1="F", what="a file in a directory that is not there")
    t.case("case", "names compare without case and keep the case they were made with")
    a = t.lock(d, "mixed")
    t.examine(a, want("name", "MiXed"), "the name as stored")
    t.unlock(a)
    t.unlock(t.lock(d, "\xe4PFEL", what="an umlaut in the other case (international mode)"))
    t.case("paths", "what a path may hold")
    t.unlock(t.lock(d, "sub/inner"))
    t.unlock(t.lock(d, "sub//MiXed", what="'//' goes up a level"))
    t.unlock(t.lock(0, "Any:ch2/MiXed", what="a device name and a colon before the path are skipped"))
    t.try_lock(d, "Any:MiXed", SHARED, "the same with a lock: the path counts from the lock")
    t.lock(d, "MiXed/x", r1="F", what="a path through a file")
    up = t.lock(d, "/", what="'/' alone: the parent")
    root = t.lock(0, "")
    t.p("SAME_LOCK", up, root, r1="T", what="the parent of the chapter's directory is the root")
    t.unlock(up); t.unlock(root)
    t.case("copy", "ACTION_COPY_DIR, ACTION_PARENT, ACTION_SAME_LOCK")
    c = t.v()
    t.p("COPY_DIR", d, var=c, r1="T")
    t.p("SAME_LOCK", d, "$%d" % c, r1="T", what="a lock and its copy are the same object")
    t.unlock("$%d" % c)
    s, f, ps, pf = t.lock(d, "sub"), t.lock(d, "MiXed"), t.v(), t.v()
    t.p("SAME_LOCK", s, d, r1="F", what="a directory and its parent are not")
    t.p("PARENT", s, var=ps, r1="T", what="the parent of a directory")
    t.p("SAME_LOCK", "$%d" % ps, d, r1="T", what="it is the chapter's directory")
    t.p("PARENT", f, var=pf, r1="T", what="the parent of a file")
    t.p("SAME_LOCK", "$%d" % pf, d, r1="T", what="it is the chapter's directory")
    for l in (s, f, "$%d" % ps, "$%d" % pf):
        t.unlock(l)
    t.case("inuse", "a locked object is not deleted")
    a = t.lock(d, "MiXed")
    t.p("DELETE_OBJECT", d, t.name("MiXed"), r1="F", r2=202, what="delete a locked file")
    t.unlock(a)
    a = t.lock(d, "sub")
    t.p("DELETE_OBJECT", d, t.name("sub/inner"), r1="T", what="delete a file in a locked directory")
    t.p("DELETE_OBJECT", d, t.name("sub"), r1="F", r2=202, what="delete the locked directory")
    t.unlock(a)
    t.p("DELETE_OBJECT", d, t.name("sub"), r1="T", what="delete it unlocked")
    t.case("dirlock", "the lock ACTION_CREATE_DIR returns, and an exclusive lock on a directory")
    a = t.mkdir(d, "made")
    t.try_lock(d, "made", SHARED, "a shared lock beside the lock of CREATE_DIR")
    t.unlock(a)
    a = t.lock(d, "made", EXCL)
    t.try_open(d, "made/file", "FINDOUTPUT", what="a file made in an exclusively locked directory")
    t.unlock(a)
    t.case("zero", "the zero lock (the root) where a lock is expected")
    t.try_lock(0, "ch2", 0, "a lock mode that is neither shared nor exclusive")
    c = t.v()
    t.p("COPY_DIR", 0, var=c, what="COPY_DIR of the zero lock")
    t.emit("z $%d" % c)
    t.p("FREE_LOCK", "$%d" % c, r1="T", what="unlock the copy", opt=True)
    t.mark()
    t.p("FREE_LOCK", 0, what="FREE_LOCK of the zero lock")
    return t


def ch3():
    t = T("ch3", "Files: open, read, write, seek, size")
    d = t.workdir()
    P = pat(7, 10000)
    t.case("create", "a new file takes 10000 bytes and gives them back")
    f = t.open(d, "f1", "FINDOUTPUT")
    t.write(f, 7, 10000)
    t.seek(f, 0, CUR, r1=10000, what="the position after the write")
    t.examine(f, want("size", 10000), "the size while the file is open", action="EXAMINE_FH")
    t.close(f)
    f = t.open(d, "f1")
    t.read(f, 10000, P)
    t.read(f, 100, b"", what="a read at the end: 0 bytes")
    t.close(f)
    t.case("openerr", "what cannot be opened")
    t.open(d, "nothere", r1="F", r2=205)
    t.unlock(t.mkdir(d, "dir"))
    t.open(d, "dir", r1="F", r2=212, what="open a directory")
    t.open(d, "dir", "FINDOUTPUT", r1="F", what="a new file over a directory")
    t.open(d, "nodir/x", "FINDOUTPUT", r1="F", what="a new file in a directory that is not there")
    t.case("update", "MODE_READWRITE makes a missing file and keeps an existing one")
    t.close(t.open(d, "upd", "FINDUPDATE"))
    t.stat(d, "upd", want("size", 0), "the file made")
    t.close(t.open(d, "f1", "FINDUPDATE"))
    t.stat(d, "f1", want("size", 10000), "the file kept")
    t.case("truncate", "MODE_NEWFILE empties an existing file")
    t.mkfile(d, "trunc", 3, 5000)
    t.close(t.open(d, "trunc", "FINDOUTPUT"))
    t.stat(d, "trunc", want("size", 0), "the file after the second open")
    t.case("sharing", "who may open a file that is open")
    a = t.open(d, "f1", fh=4)
    b = t.open(d, "f1", fh=5, what="a second reader")
    t.open(d, "f1", "FINDOUTPUT", fh=6, r1="F", r2=202, what="a writer beside readers")
    t.p("DELETE_OBJECT", d, t.name("f1"), r1="F", r2=202, what="delete the open file")
    t.close(a); t.close(b)
    a = t.open(d, "excl", "FINDOUTPUT", fh=4)
    t.open(d, "excl", fh=5, r1="F", r2=202, what="a reader beside the writer")
    t.close(a)
    a = t.open(d, "f1", "FINDUPDATE", fh=4)
    t.try_open(d, "f1", "FINDUPDATE", fh=5, r1="T", what="a second read/write open (dos.h: the mode is shared)")
    t.try_open(d, "f1", "FINDINPUT", fh=5, r1="T", what="a reader beside the read/write open")
    t.close(a)
    t.case("seek", "ACTION_SEEK returns the old position and refuses places outside the file")
    f = t.open(d, "f1")
    t.seek(f, 100, BEG, r1=0)
    t.seek(f, 50, CUR, r1=100)
    t.seek(f, 0, END, r1=150)
    t.seek(f, -10000, END, r1=10000)
    t.seek(f, 0, CUR, r1=0)
    t.seek(f, -1, BEG, r1=-1, r2=219)
    t.seek(f, 1, END, r1=-1, r2=219)
    t.seek(f, 10001, BEG, r1=-1, r2=219)
    t.seek(f, -10001, END, r1=-1, r2=219)
    t.seek(f, 0, CUR, what="the position after refused seeks", exact=True)
    t.seek(f, 500, BEG, what="to 500")
    t.read(f, 1024, P[500:1524])
    t.seek(f, 9990, BEG, r1=1524)
    t.read(f, 100, P[9990:], what="a read across the end: the 10 bytes left")
    t.close(f)
    t.case("overwrite", "bytes written into the middle and behind the end")
    f = t.open(d, "f1", "FINDUPDATE")
    t.seek(f, 4000, BEG, r1=0)
    t.write(f, 9, 3000)
    t.seek(f, 0, END, r1=7000)
    t.write(f, 11, 2500)
    t.close(f)
    whole = P[:4000] + pat(9, 3000) + P[7000:] + pat(11, 2500)
    f = t.open(d, "f1")
    t.read(f, 20000, whole)
    t.close(f)
    t.case("nobytes", "reads and writes of no bytes")
    f = t.open(d, "f1", "FINDUPDATE")
    t.p("WRITE", f, "@%d" % BUF, 0, r1=0, what="write 0 bytes")
    t.p("READ", f, "@%d" % BUF, 0, r1=0, what="read 0 bytes")
    t.close(f)
    t.stat(d, "f1", want("size", 12500), "the size after")
    t.case("oldwrite", "a write through a handle opened with MODE_OLDFILE")
    t.mkfile(d, "ow", 1, 100)
    f = t.open(d, "ow")
    t.write(f, 2, 50, r1=None, what="write 50 bytes")
    t.close(f)
    t.stat(d, "ow", note("size"), "the file after")
    t.case("large", "570000 bytes in three writes, read back whole and around block borders")
    n = 190000
    big = pat(20, n) + pat(21, n) + pat(22, n)
    f = t.open(d, "big", "FINDOUTPUT")
    for i in range(3):
        t.write(f, 20 + i, n)
    t.close(f)
    f = t.open(d, "big")
    for i in range(3):
        t.read(f, n, big[i * n:(i + 1) * n])
    at = 3 * n
    for pos in (511, 512, 513, 1023, 1024, 65535, 65536, n - 1, 2 * n - 3, 3 * n - 100):
        t.seek(f, pos, BEG, r1=at)
        t.read(f, 1030, big[pos:pos + 1030])
        at = min(pos + 1030, 3 * n)
    t.close(f)
    t.case("setsize", "ACTION_SET_FILE_SIZE cuts and grows a file")
    t.mkfile(d, "sz", 5, 10000)
    f = t.open(d, "sz", "FINDUPDATE")
    t.p("SET_FILE_SIZE", f, 5000, BEG, r1=5000, what="cut to 5000")
    t.examine(f, want("size", 5000), "the size", action="EXAMINE_FH")
    t.p("SET_FILE_SIZE", f, 20000, BEG, r1=20000, what="grown to 20000")
    t.p("SET_FILE_SIZE", f, -100, END, r1=19900, what="100 off the end")
    t.seek(f, 1000, BEG, r1=0)
    t.p("SET_FILE_SIZE", f, 0, CUR, r1=1000, what="cut at the position")
    t.seek(f, 0, END, r1=1000, what="the position stays in the file")
    t.p("SET_FILE_SIZE", f, -1, BEG, r1=-1, what="a negative size")
    t.close(f)
    f = t.open(d, "sz")
    t.read(f, 2000, pat(5, 1000), what="the 1000 bytes left")
    t.close(f)
    t.case("setsize2", "a file cut below another handle's position")
    a, b = t.open(d, "sz", fh=4), t.open(d, "sz", fh=5)
    t.seek(b, 900, BEG, r1=0)
    t.p("SET_FILE_SIZE", a, 100, BEG, what="cut to 100 while the other handle is at 900", exact=True)
    t.seek(b, 0, CUR, what="the other handle's position after", exact=True)
    t.close(a); t.close(b)
    t.case("fhlock", "locks from handles, handles from locks")
    f, v1, v2 = t.open(d, "f1"), t.v(), t.v()
    t.p("PARENT_FH", f, var=v1, r1="T")
    t.p("SAME_LOCK", "$%d" % v1, d, r1="T", what="the handle's parent is the directory")
    t.unlock("$%d" % v1)
    t.p("COPY_DIR_FH", f, var=v2, r1="T")
    t.examine("$%d" % v2, want("name", "f1"), "the lock from the handle names the file")
    t.unlock("$%d" % v2)
    t.close(f)
    l, v = t.lock(d, "f1"), t.v()
    t.emit("w @5 36 0")
    t.p("FH_FROM_LOCK", "%5", l, r1="T")
    t.emit("l %d @5 36" % v)
    t.read("$%d" % v, 100, whole[:100])
    t.close("$%d" % v, what="close (the lock went into the handle)")
    t.unlock(t.lock(d, "f1", EXCL, what="no lock is left: an exclusive one is given"))
    l = t.lock(d, "dir")
    t.p("FH_FROM_LOCK", "%5", l, r1="F", r2=212, what="FH_FROM_LOCK with a directory's lock")
    t.unlock(l)
    t.case("chmode", "ACTION_CHANGE_MODE")
    f = t.open(d, "f1", fh=4)
    t.p("CHANGE_MODE", 1, "%4", EXCL, r1="T", what="the handle to exclusive")
    t.open(d, "f1", fh=5, r1="F", r2=202, what="another reader now")
    t.p("CHANGE_MODE", 1, "%4", SHARED, r1="T", what="back to shared")
    g = t.open(d, "f1", fh=5, what="another reader now")
    t.p("CHANGE_MODE", 1, "%4", EXCL, r1="F", r2=202, what="to exclusive beside the other reader")
    t.close(f); t.close(g)
    a = t.lock(d, "f1")
    t.p("CHANGE_MODE", 0, a, EXCL, r1="T", what="a lock to exclusive")
    t.lock(d, "f1", r1="F", r2=202, what="a shared lock beside it")
    t.unlock(a)
    t.case("protect", "the protection bits are obeyed")
    t.mkfile(d, "prot", 1, 10)
    n0 = lambda: t.name("prot")
    t.p("SET_PROTECT", 0, d, n0(), 8, r1="T", what="read protect")
    t.emit("w @4 36 0")
    io = t.p("FINDINPUT", "%4", d, n0(), var=61, what="open to read")
    t.emit("l 62 @4 36")
    t.emit("z $61")
    ir = t.p("READ", "$62", "@%d" % BUF, 10, what="read 10 bytes", opt=True, exact=True)
    t.p("END", "$62", r1="T", what="close", opt=True, quiet=True)
    t.mark()
    t.post([io, ir], lambda r: None if not r[0][0] or (r[1] is not SKIP and r[1][0] <= 0) else "the open and the read both worked",
           "a read protected file gives no bytes")
    t.p("SET_PROTECT", 0, d, n0(), 4, r1="T", what="write protect")
    t.open(d, "prot", "FINDOUTPUT", r1="F", r2=223, what="open as a new file")
    t.stat(d, "prot", want("size", 10), "the refused open left the content")
    t.try_open(d, "prot", "FINDUPDATE", what="open read/write (write protected)")
    t.p("SET_PROTECT", 0, d, n0(), 1, r1="T", what="delete protect")
    t.p("DELETE_OBJECT", d, n0(), r1="F", r2=222, what="delete")
    t.p("SET_PROTECT", 0, d, n0(), 0, r1="T", what="all allowed")
    t.p("DELETE_OBJECT", d, n0(), r1="T", what="delete")
    return t


def ch4():
    t = T("ch4", "Directories: create, list, rename, delete")
    d = t.workdir()
    t.case("create", "ACTION_CREATE_DIR")
    t.unlock(t.mkdir(d, "d"))
    t.mkdir(d, "d", r1="F", r2=203, what="a directory that exists")
    t.mkfile(d, "file", 1, 10)
    t.mkdir(d, "file", r1="F", r2=203, what="a directory named as a file")
    t.unlock(t.mkdir(d, "d/e", what="a directory in a directory"))
    t.mkdir(d, "nodir/e", r1="F", what="a directory in one that is not there")
    t.case("delete", "ACTION_DELETE_OBJECT")
    t.p("DELETE_OBJECT", d, t.name("d"), r1="F", r2=216, what="a directory that is not empty")
    t.p("DELETE_OBJECT", d, t.name("d/e"), r1="T")
    t.p("DELETE_OBJECT", d, t.name("d"), r1="T", what="the directory, empty now")
    t.lock(d, "d", r1="F", r2=205, what="lock it after")
    t.p("DELETE_OBJECT", d, t.name("nothere"), r1="F", r2=205, what="a name that is not there")
    t.case("list", "EXAMINE_OBJECT and EXAMINE_NEXT list a directory: every entry once, then NO_MORE_ENTRIES")
    t.unlock(t.mkdir(d, "ls"))
    base = t.floor
    ls = t.lock(d, "ls")
    t.keep()
    idx = listing(t, ls, 2)
    t.post(idx, lambda r: entries(r)[1] or same_names(entries(r)[0], []), "an empty directory")
    exp = {}
    for i in range(20):
        exp["file%02d" % i] = i * 37
        t.mkfile(ls, "file%02d" % i, i, i * 37)
    for i in range(3):
        exp["dir%d" % i] = None
        t.unlock(t.mkdir(ls, "dir%d" % i))
    t.p("SET_COMMENT", 0, ls, t.name("file07"), t.name("a comment", 1), r1="T")
    def listed(get):
        def check(r):
            got, bad = get(r)
            if bad: return bad
            bad = same_names(got, exp)
            if bad: return bad
            for n, size in exp.items():
                e = got[n]
                if "type" in e and (e["type"] > 0) != (size is None): return "%s has type %d" % (n, e["type"])
                if "size" in e and size is not None and e["size"] != size: return "%s has size %d" % (n, e["size"])
            if got["file07"].get("comment", "a comment") != "a comment": return "file07's comment is %r" % got["file07"]["comment"]
        return check
    idx = listing(t, ls, 26)
    t.post(idx, listed(entries), "20 files and 3 directories by EXAMINE_NEXT")
    t.case("exall", "ACTION_EXAMINE_ALL, every data level, in a buffer too small for one call")
    for level in range(1, 7):
        idx = exall(t, ls, level, 512, 14)
        t.post(idx, listed(lambda r, level=level: exall_entries(r, level, 512)),
               "ED level %d: the same 23 entries" % level)
    for o in (0, 4, 8, 12):
        t.emit("w @%d %d 0" % (CTL, o))
    t.p("EXAMINE_ALL", ls, "@%d" % BUF, 512, 9, "@%d" % CTL, r1="F", r2=115, what="a data level that does not exist")
    t.case("scan", "a directory emptied while it is listed: every entry seen once")
    t.p("EXAMINE_OBJECT", ls, "%%%d" % FIB, r1="T", what="examine the directory")
    idx = []
    for _ in range(25):
        idx.append(t.p("EXAMINE_NEXT", ls, "%%%d" % FIB, var=61, quiet=True, opt=True))
        idx.append(t.dump(FIB, 228, None, "", quiet=True, opt=True))
        t.emit("z $61")
        t.emit("w @%d 0 0" % MISC)          # the entry's name as a BSTR of its own
        for o in range(0, 36, 4):
            t.emit("l 60 @%d %d" % (FIB, 8 + o))
            t.emit("w @%d %d $60" % (MISC, o))
        idx.append(t.p("DELETE_OBJECT", ls, "%%%d" % MISC, quiet=True, opt=True))
    t.mark()
    def scanned(r):
        seen = []
        for k in range(0, len(r), 3):
            if r[k] is SKIP or not r[k][0]:
                if r[k] is not SKIP and r[k][1] != 232: return "the listing ends with %s" % err(r[k][1])
                break
            seen.append(fib(r[k + 1])["name"])
            if r[k + 2] is SKIP or not r[k + 2][0]: return "delete of %s: %s" % (seen[-1], show(r[k + 2]))
        if len(set(seen)) != len(seen): return "listed twice: %s" % sorted(n for n in set(seen) if seen.count(n) > 1)[:4]
        return same_names(seen, exp)
    t.post(idx, scanned, "each of the 23 entries listed once and deleted")
    idx = listing(t, ls, 2)
    t.post(idx, lambda r: entries(r)[1] or same_names(entries(r)[0], []), "the directory is empty after")
    t.case("many", "200 files in one directory, counted, then deleted")
    many = {"m%03d" % i: 0 for i in range(200)}
    for n in many:
        t.mkfile(ls, n, quiet=True)
    idx = exall(t, ls, 1, 8192, 12)
    t.post(idx, lambda r: exall_entries(r, 1, 8192)[1] or same_names(exall_entries(r, 1, 8192)[0], many), "200 names by EXAMINE_ALL")
    dl = [t.p("DELETE_OBJECT", ls, t.name(n), quiet=True) for n in many]
    t.post(dl, lambda r: None if all(x[0] for x in r) else "%d deletes failed" % sum(not x[0] for x in r), "200 deletes")
    t.unlock(ls)
    t.p("DELETE_OBJECT", d, t.name("ls"), r1="T", what="the directory itself")
    t.floor = base
    t.case("rename", "ACTION_RENAME_OBJECT on files")
    ren = lambda a, b, **kw: t.p("RENAME_OBJECT", d, t.name(a), d, t.name(b, 1), **kw)
    t.mkfile(d, "r1", 1, 100)
    ren("r1", "r2", r1="T", what="within the directory")
    t.lock(d, "r1", r1="F", r2=205, what="the old name is gone")
    t.stat(d, "r2", want("size", 100), "the new name has the file")
    t.unlock(t.mkdir(d, "rd"))
    ren("r2", "rd/r3", r1="T", what="into a subdirectory")
    t.stat(d, "rd/r3", want("size", 100), "the file there")
    ren("rd/r3", "r4", r1="T", what="back up")
    t.mkfile(d, "o1", 2, 5)
    ren("r4", "o1", r1="F", r2=203, what="onto a name that exists")
    t.stat(d, "o1", want("size", 5), "the file that was there is untouched")
    ren("nothere", "x", r1="F", r2=205, what="a source that is not there")
    ren("r4", "nodir/x", r1="F", what="into a directory that is not there")
    ren("r4", "R4", r1="T", what="to the same name in another case")
    t.stat(d, "r4", want("name", "R4"), "the name as stored")
    ren("R4", "R4", what="onto itself")
    t.stat(d, "R4", want("size", 100), "the file after")
    t.case("renamedir", "ACTION_RENAME_OBJECT on directories")
    t.unlock(t.mkdir(d, "tree"))
    t.unlock(t.mkdir(d, "tree/in"))
    t.mkfile(d, "tree/in/f", 3, 77)
    ren("tree", "tree2", r1="T", what="a directory with content")
    t.stat(d, "tree2/in/f", want("size", 77), "the content under the new name")
    ren("tree2", "tree2/in/loop", r1="F", what="a directory into its own subdirectory")
    t.stat(d, "tree2/in/f", want("size", 77), "the tree is still whole")
    l, p = t.lock(d, "tree2/in"), t.v()
    ren("tree2/in", "moved", r1="T", what="a locked directory, to another parent")
    t.examine(l, want("name", "moved"), "the lock sees the new name")
    t.p("PARENT", l, var=p, r1="T", what="the lock's parent")
    t.p("SAME_LOCK", "$%d" % p, d, r1="T", what="it is the new parent")
    t.unlock("$%d" % p); t.unlock(l)
    t.stat(d, "moved/f", want("size", 77), "the content moved with it")
    return t


def ch5():
    t = T("ch5", "Metadata: comment, protection, date, owner, names")
    d = t.workdir()
    t.mkfile(d, "m", 1, 10)
    t.unlock(t.mkdir(d, "md"))
    c79 = "c" * 79
    com = lambda text, **kw: t.p("SET_COMMENT", 0, d, t.name("m"), t.name(text, 1), **kw)
    t.case("comment", "ACTION_SET_COMMENT: 79 characters fit, 80 do not")
    com(c79, r1="T", what="79 characters")
    t.stat(d, "m", want("comment", c79), "the comment as stored")
    com("d" * 80, r1="F", r2=220, what="80 characters")
    t.stat(d, "m", want("comment", c79), "the comment is the old one")
    com("", r1="T", what="an empty comment")
    t.stat(d, "m", want("comment", ""), "the comment is gone")
    t.p("SET_COMMENT", 0, d, t.name("nothere"), t.name("x", 1), r1="F", r2=205, what="on a name that is not there")
    t.p("SET_COMMENT", 0, d, t.name("md"), t.name("on a directory", 1), r1="T", what="on a directory")
    t.stat(d, "md", want("comment", "on a directory"), "the directory's comment")
    t.case("protect", "ACTION_SET_PROTECT stores the bits")
    for mask in (0xF0, 0x0F, 0xFF, 0x00):
        t.p("SET_PROTECT", 0, d, t.name("m"), mask, r1="T", what="mask %02x" % mask)
        t.stat(d, "m", lambda f, mask=mask: None if f["prot"] & 0xFF == mask else "stored %x" % f["prot"], "the bits as stored")
    t.p("SET_PROTECT", 0, d, t.name("m"), 0xFF00, r1="T", what="the group and other bits")
    t.stat(d, "m", note("prot"), "the bits as stored")
    t.p("SET_PROTECT", 0, d, t.name("m"), 0x10, r1="T", what="archived")
    f = t.open(d, "m", "FINDUPDATE")
    t.write(f, 2, 5)
    t.close(f)
    t.stat(d, "m", note("prot"), "the archive bit after a write")
    t.p("SET_PROTECT", 0, d, t.name("nothere"), 0, r1="F", r2=205, what="on a name that is not there")
    t.case("date", "ACTION_SET_DATE, and what changes a date")
    stamp = (5000, 720, 1500)
    for i, x in enumerate(stamp):
        t.emit("w @%d %d %d" % (MISC, 4 * i, x))
    t.p("SET_DATE", 0, d, t.name("m"), "@%d" % MISC, r1="T")
    t.stat(d, "m", want("date", stamp), "the date as stored")
    t.p("SET_DATE", 0, d, t.name("md"), "@%d" % MISC, r1="T", what="on a directory")
    t.stat(d, "md", want("date", stamp), "the directory's date")
    t.p("SET_DATE", 0, d, t.name("nothere"), "@%d" % MISC, r1="F", r2=205, what="on a name that is not there")
    f = t.open(d, "m", "FINDUPDATE")
    t.write(f, 3, 5)
    t.close(f)
    t.stat(d, "m", lambda f: "still %r" % (f["date"],) if f["date"] == stamp else None, "a write gives the file a new date")
    t.mkfile(d, "md/new", 1, 1)
    t.stat(d, "md", lambda f: ("info", "changed" if f["date"] != stamp else "kept", True), "a directory's date when a file is made in it")
    t.close(t.open(d, "m"))
    t.case("owner", "ACTION_SET_OWNER")
    t.p("SET_OWNER", 0, d, t.name("m"), 100 << 16 | 200, what="user 100, group 200")
    t.stat(d, "m", note("uid", "gid"), "the owner as stored")
    t.case("names", "names of 30 to 108 characters: taken whole or refused, never changed")
    t.unlock(t.mkdir(d, "names"))
    nd = t.lock(d, "names")
    t.keep()
    lens = (30, 31, 32, 60, 107, 108)
    opens = [t.try_open(nd, chr(97 + i) * n, "FINDOUTPUT", what="a name of %d characters" % n) for i, n in enumerate(lens)]
    idx = listing(t, nd, len(lens) + 2)
    def names(r):
        got, bad = entries(r[len(lens):])
        if bad: return bad
        out, wrong = [], False
        for i, n in enumerate(lens):
            name = chr(97 + i) * n
            stored = [len(g) for g in got if g[:1] == name[:1]]
            if not r[i][0]: out.append("%d refused (%s)" % (n, err(r[i][1])))
            elif stored == [n]: out.append("%d stored" % n)
            else:
                out.append("%d STORED AS %s" % (n, stored)); wrong = True
        return ", ".join(out) if wrong else ("info", ", ".join(out), True)
    t.post(opens + idx, names, "what became of each name")
    t.case("clash", "two long names that differ only behind character 31")
    t.unlock(t.mkdir(d, "clash"))
    cd = t.lock(d, "clash")
    a = t.try_open(cd, "p" * 31 + "AAAA", "FINDOUTPUT", seed=1, n=100, what="the first name, 100 bytes")
    b = t.try_open(cd, "p" * 31 + "BBBB", "FINDOUTPUT", seed=2, n=50, what="the second name, 50 bytes")
    idx = listing(t, cd, 4)
    def clash(r):
        got, bad = entries(r[2:])
        if bad: return bad
        made = bool(r[0][0]) + bool(r[1][0])
        text = "%d opens worked, %d files: %s" % (made, len(got), sorted((len(n), f["size"]) for n, f in got.items()))
        return text if len(got) != made else ("info", text, True)
    t.post([a, b] + idx, clash, "as many files as opens that worked")
    t.case("badnames", "names no directory entry can have")
    t.try_open(d, "", "FINDOUTPUT", what="an empty name")
    t.try_open(d, "a:b", "FINDOUTPUT", what="a colon in the name")
    t.unlock(nd); t.unlock(cd)
    return t


def ch6():
    t = T("ch6", "Links: hard and soft")
    d = t.workdir()
    P = pat(1, 3000)
    link = lambda name, target, soft, **kw: t.p("MAKE_LINK", d, t.name(name), target, soft, **kw)
    t.case("hard", "a hard link to a file is the file under another name")
    t.mkfile(d, "target", 1, 3000)
    l = t.lock(d, "target")
    link("hard", l, 0, r1="T", what="MAKE_LINK hard")
    t.unlock(l)
    t.stat(d, "hard", want("size", 3000), "a lock on the link shows the file's size")
    def types(expected):
        def check(r):
            got, bad = entries(r)
            if bad: return bad
            got = {n: f["type"] for n, f in got.items()}
            return None if got == expected else "types %r" % sorted(got.items())
        return check
    t.post(listing(t, d, 4), types(dict(target=-3, hard=-4)), "the directory lists the link as ST_LINKFILE (-4)")
    f = t.open(d, "hard")
    t.read(f, 3000, P)
    t.close(f)
    f = t.open(d, "hard", "FINDUPDATE")
    t.seek(f, 0, END, r1=0)
    t.write(f, 2, 500)
    t.close(f)
    f = t.open(d, "target")
    t.read(f, 4000, P + pat(2, 500), what="the file after a write through the link")
    t.close(f)
    t.stat(d, "hard", want("size", 3500), "the link's size follows")
    l = t.lock(d, "target")
    link("hard", l, 0, r1="F", r2=203, what="a link under a name that exists")
    t.unlock(l)
    t.case("harddel", "deleting the file leaves the link with the data")
    t.p("DELETE_OBJECT", d, t.name("target"), r1="T", what="delete the file")
    f = t.open(d, "hard")
    t.read(f, 4000, P + pat(2, 500), what="read the link")
    t.close(f)
    t.stat(d, "hard", want("size", 3500), "the link is the file now")
    t.case("harddir", "a hard link to a directory")
    t.unlock(t.mkdir(d, "dir"))
    t.mkfile(d, "dir/in", 3, 10)
    l = t.lock(d, "dir")
    link("hdir", l, 0, r1="T", what="MAKE_LINK hard to a directory")
    t.unlock(l)
    t.post(listing(t, d, 5), types(dict(hard=-3, dir=2, hdir=4)), "the directory lists the link as ST_LINKDIR (4)")
    t.stat(d, "hdir/in", want("size", 10), "a file reached through the link")
    t.p("DELETE_OBJECT", d, t.name("hdir"), r1="T", what="delete the link (its directory is not empty)")
    t.stat(d, "dir/in", want("size", 10), "the directory and its file are still there")
    t.case("soft", "a soft link stores a path; the handler answers IS_SOFT_LINK and READ_LINK gives the path")
    t.mkfile(d, "target2", 4, 20)
    t.name("ch6/target2", 2)
    link("soft", "&2", 1, r1="T", what="MAKE_LINK soft")
    t.lock(d, "soft", r1="F", r2=233, what="lock the link")
    t.open(d, "soft", r1="F", r2=233, what="open the link")
    def path(expected):
        def check(b):
            got = b[:b.index(0)].decode("latin-1") if 0 in b else "?"
            return None if got.lower().endswith(expected) else "the path is %r" % got
        return check
    t.name("soft", 3)
    t.p("READ_LINK", d, "&3", "@%d" % BUF, 256, r1="P", what="READ_LINK")
    t.dump(BUF, 64, path("ch6/target2"), "the path returned")
    t.p("READ_LINK", d, "&3", "@%d" % BUF, 4, what="READ_LINK into 4 bytes", exact=True)
    t.name("ch6/dir", 2)
    link("softdir", "&2", 1, r1="T", what="a soft link to a directory")
    t.lock(d, "softdir/in", r1="F", r2=233, what="a path through it")
    t.name("softdir/in", 3)
    t.p("READ_LINK", d, "&3", "@%d" % BUF, 256, r1="P", what="READ_LINK of the path through it")
    t.dump(BUF, 64, path("ch6/dir/in"), "the path returned: the link replaced, the rest kept")
    t.name("nowhere", 2)
    link("dangling", "&2", 1, r1="T", what="a soft link to nothing")
    t.post(listing(t, d, 10), types(dict(hard=-3, dir=2, target2=-3, soft=3, softdir=3, dangling=3)),
           "the directory lists soft links as ST_SOFTLINK (3)")
    t.p("DELETE_OBJECT", d, t.name("soft"), r1="T", what="delete the soft link")
    t.stat(d, "target2", want("size", 20), "its target is untouched")
    return t


def ch7():
    t = T("ch7", "Record locks and notification")
    d = t.workdir()
    t.case("record", "ACTION_LOCK_RECORD and ACTION_FREE_RECORD (immediate modes only)")
    t.mkfile(d, "rec", 1, 1000)
    a, b = t.open(d, "rec", fh=4), t.open(d, "rec", fh=5)
    X, S = 1, 3                             # REC_EXCLUSIVE_IMMED, REC_SHARED_IMMED
    t.p("LOCK_RECORD", a, 0, 100, X, 0, r1="T", what="bytes 0..99 exclusive, first handle")
    t.p("LOCK_RECORD", b, 50, 100, X, 0, r1="F", r2=241, what="bytes 50..149 exclusive, second handle")
    t.p("LOCK_RECORD", b, 0, 10, S, 0, r1="F", r2=241, what="bytes 0..9 shared, second handle")
    t.p("LOCK_RECORD", b, 100, 100, X, 0, r1="T", what="bytes 100..199: beside the first")
    t.p("FREE_RECORD", a, 0, 100, r1="T", what="free the first")
    t.p("FREE_RECORD", a, 0, 100, r1="F", r2=240, what="free it again")
    t.p("LOCK_RECORD", a, 500, 100, S, 0, r1="T", what="bytes 500..599 shared, first handle")
    t.p("LOCK_RECORD", b, 500, 100, S, 0, r1="T", what="the same shared, second handle")
    t.p("FREE_RECORD", a, 500, 100, what="free")
    t.p("FREE_RECORD", b, 500, 100, what="free")
    t.p("FREE_RECORD", b, 100, 100, what="free")
    t.close(a); t.close(b)
    t.case("notify", "ACTION_ADD_NOTIFY: a signal when the watched file changes")
    NR = 8
    def request(name, flags):
        t.name("X:ch7/" + name, 4)
        for o, x in ((0, "&4"), (4, "&4"), (8, 0), (12, flags), (16, "$50"), (20, 14 << 24)) + tuple((o, 0) for o in range(24, 48, 4)):
            t.emit("w @%d %d %s" % (NR, o, x))
    def change(name, seed):
        f = t.open(d, name, "FINDUPDATE", what="write the file")
        t.write(f, seed, 10)
        t.close(f)
        t.emit("t 100")
    t.mkfile(d, "watched", 1, 10)
    t.emit("k 50")
    t.keep()
    request("watched", 2)                   # NRF_SEND_SIGNAL
    t.sig(None, quiet=True)
    t.p("ADD_NOTIFY", "@%d" % NR, r1="T")
    t.emit("t 25")
    t.sig(0, "no signal before a change")
    change("watched", 2)
    t.sig(1, "a signal within two seconds of the write")
    t.p("SET_COMMENT", 0, d, t.name("watched"), t.name("x", 1), r1="T", what="change the comment")
    t.emit("t 100")
    t.sig(None, "a signal for the comment")
    t.p("REMOVE_NOTIFY", "@%d" % NR, r1="T")
    change("watched", 3)
    t.sig(0, "no signal after REMOVE_NOTIFY")
    t.case("notify2", "NRF_NOTIFY_INITIAL, a directory, a file that does not exist yet")
    request("watched", 2 | 16)
    t.p("ADD_NOTIFY", "@%d" % NR, r1="T", what="ADD_NOTIFY with NRF_NOTIFY_INITIAL")
    t.emit("t 25")
    t.sig(1, "a signal at once")
    t.p("REMOVE_NOTIFY", "@%d" % NR, r1="T")
    t.unlock(t.mkdir(d, "wd"))
    request("wd", 2)
    t.p("ADD_NOTIFY", "@%d" % NR, r1="T", what="ADD_NOTIFY on a directory")
    t.mkfile(d, "wd/new", 1, 1)
    t.emit("t 100")
    t.sig(None, "a signal for a file made in it")
    t.p("REMOVE_NOTIFY", "@%d" % NR, r1="T")
    request("later", 2)
    t.p("ADD_NOTIFY", "@%d" % NR, r1="T", what="ADD_NOTIFY on a name that is not there")
    t.mkfile(d, "later", 1, 1)
    t.emit("t 100")
    t.sig(1, "a signal when the file is made")
    t.p("REMOVE_NOTIFY", "@%d" % NR, r1="T")
    return t


def ch8():
    t = T("ch8", "A full volume")
    d = t.workdir()
    n, k = 190000, 60
    used = lambda b: u32(b, 16)
    t.case("fill", "writes until nothing fits: full writes, then DISK_FULL, never a wrong count")
    t.p("DISK_INFO", "%%%d" % INFO, r1="T")
    i0 = t.dump(INFO, 36, None, "", quiet=True)
    f = t.open(d, "fill", "FINDOUTPUT")
    t.keep()
    t.emit("f @%d 33 %d" % (BUF, n))
    ws = [t.p("WRITE", f, "@%d" % BUF, n, quiet=True) for _ in range(k)]
    def filled(r):
        full = sum(x[0] == n for x in r)
        rest = r[full:]
        text = "%d full writes, then %s" % (full, show(rest[0]) if rest else "nothing")
        if not rest: return "the volume took all %d writes" % k
        if any(x[0] == n for x in rest): return "a full write after a failed one: " + text
        if rest[0][0] not in (-1,) and not 0 <= rest[0][0] < n: return "impossible count: " + text
        if rest[-1] != (-1, 221): return "the last write: %s; %s" % (show(rest[-1]), text)
        return ("info", text)
    t.post(ws, filled, "%d writes of %d bytes" % (k, n))
    t.p("EXAMINE_FH", f, "%%%d" % FIB, r1="T", what="examine the open file")
    sz = t.dump(FIB, 228, None, "", quiet=True)
    def size(r):
        full, got = sum(x[0] == n for x in r[:-1]), fib(r[-1])["size"]
        part = [x[0] for x in r[:-1] if 0 < x[0] < n]
        return None if got == full * n + sum(part) else "the file has %d bytes, the writes returned %d" % (got, full * n + sum(part))
    t.post(ws + [sz], size, "the file's size is what the writes returned")
    t.case("fullops", "what a full volume still does")
    t.try_lock(d, "x", None, "make a directory", action="CREATE_DIR")
    t.try_open(d, "tiny", "FINDOUTPUT", seed=1, n=1, what="make a file of one byte")
    t.p("SET_COMMENT", 0, d, t.name("fill"), t.name("full", 1), what="set a comment")
    t.close(f)
    f = t.open(d, "fill")
    t.read(f, n, pat(33, n), what="the first %d bytes" % n)
    t.seek(f, 20 * n, BEG, r1=n)
    t.read(f, n, pat(33, n), what="%d bytes from 3.8 MB on" % n)
    t.close(f)
    t.case("release", "deleting the file gives the space back")
    t.p("DELETE_OBJECT", d, t.name("fill"), r1="T")
    t.p("FLUSH", r1="T")
    t.p("DISK_INFO", "%%%d" % INFO, r1="T")
    i1 = t.dump(INFO, 36, None, "", quiet=True)
    def back(r):
        before, after, blocks = used(r[0]), used(r[1]), u32(r[0], 12)
        text = "%d blocks used before, %d after, of %d" % (before, after, blocks)
        return text if after > before + blocks // 20 else ("info", text)
    t.post([i0, i1], back, "the blocks used are back to what they were (within 5 %)")
    t.mkfile(d, "again", 5, n)
    f = t.open(d, "again")
    t.read(f, n, pat(5, n), what="a new file of %d bytes reads back" % n)
    t.close(f)
    return t


def ch9():
    t = T("ch9", "Volume control: relabel, write protection, inhibit")
    d = t.workdir()
    P = pat(4, 2000)
    files = ("keep", "wdel", "wcom", "wren", "wnew")
    for n in files:
        t.mkfile(d, n, 4, 2000)
    t.unlock(d)
    t.case("relabel", "ACTION_RENAME_DISK")
    t.p("RENAME_DISK", t.name("Renamed"), r1="T")
    root = t.lock(0, "")
    t.examine(root, want("name", "Renamed"), "the root's name")
    t.unlock(root)
    t.p("RENAME_DISK", t.name("a:b"), what="a name with a colon", r1="F")
    t.p("RENAME_DISK", t.name("PktVol"), r1="T", what="back")
    t.case("wprotect", "ACTION_WRITE_PROTECT: nothing is written, everything is read")
    t.p("WRITE_PROTECT", -1, 4660, r1="T", what="protect with a key")
    t.mkdir(0, "ch9/wp", r1="F", r2=214, what="make a directory")
    t.open(0, "ch9/wnew", "FINDOUTPUT", r1="F", r2=214, what="open as a new file")
    t.p("DELETE_OBJECT", 0, t.name("ch9/wdel"), r1="F", r2=214, what="delete")
    t.p("SET_COMMENT", 0, 0, t.name("ch9/wcom"), t.name("x", 1), r1="F", r2=214, what="set a comment")
    t.p("RENAME_OBJECT", 0, t.name("ch9/wren"), 0, t.name("ch9/wren2", 1), r1="F", r2=214, what="rename")
    f = t.open(0, "ch9/keep")
    t.read(f, 2000, P)
    t.close(f)
    t.p("WRITE_PROTECT", 0, 999, r1="F", what="unprotect with another key")
    t.p("WRITE_PROTECT", 0, 4660, r1="T", what="unprotect with the key")
    t.case("wprotect2", "after the protection: nothing that was refused, or done meanwhile, shows")
    for n in files:
        t.stat(0, "ch9/" + n, want("size", 2000, want("comment", "")), "%s is as it was" % n)
        t.mark()
    t.unlock(t.mkdir(0, "ch9/wp", what="make a directory"))
    t.case("inhibit", "ACTION_INHIBIT takes the volume away and gives it back unchanged")
    t.p("INHIBIT", -1, r1="T", what="inhibit")
    t.lock(0, "ch9", r1="F", what="lock a directory meanwhile")
    t.p("DISK_INFO", "%%%d" % INFO, what="DISK_INFO meanwhile")
    t.dump(INFO, 36, lambda b: ("info", "state %d, type %r" % (u32(b, 8), b[24:28]), True), "the InfoData meanwhile")
    t.p("INHIBIT", 0, r1="T", what="uninhibit")
    t.emit("t 100")
    f = t.open(0, "ch9/keep", what="open the file after")
    t.read(f, 2000, P)
    t.close(f)
    t.case("pfs", "the handler's own identity packet")
    t.p("IS_PFS2", what="ACTION_IS_PFS2")
    return t


CHAPTERS = [ch1, ch2, ch3, ch4, ch5, ch6, ch7, ch8, ch9]


# --- running and reading --------------------------------------------------------

def xdf(img, *cmds):
    args = []
    for c in cmds:
        args += (["+"] if args else []) + list(c)
    return subprocess.run(["xdftool", img] + args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def boot(tooldir, handler, tests, run=None, files=(), fetch=()):
    """-> {chapter: its log}, the doctor's output, done.
    run: instead of the chapters one after the other, a function giving
    the start-up sequence's lines for them (lib/pfsperf.py); files: more
    (local file, name) for the work disk, copied to RAM: as well; fetch:
    files to bring back from the work disk, each under its name"""
    os.makedirs(OUT, exist_ok=True)
    pkt = pfsks.rb.build("pkt")
    hdf, work = (os.path.abspath(os.path.join(OUT, n)) for n in ("pfs.hdf", "work.hdf"))
    img = bytearray(open(SRC, "rb").read())
    pfsaio.put_handler(img, open(os.path.join(tooldir, handler), "rb").read())
    open(hdf, "wb").write(img)
    if os.path.exists(work):
        os.remove(work)
    cmds = [("create", "size=8M"), ("format", "Work", "DOS3"), ("write", pkt, "pkt")] + [("write", l, n) for l, n in files]
    for t in tests:
        s = os.path.join(OUT, t.key + ".script.txt")
        open(s, "w", encoding="latin-1").write("\n".join(t.lines) + "\n")
        cmds.append(("write", s, t.key))
    xdf(work, *cmds)
    ss = ["failat 21", 'echo "" >ram:enter', "copy WDH0:pkt ram:pkt"] + ["copy WDH0:%s ram:%s" % (n, n) for _, n in files] + [
          "pfsformat DEVICE=PDH0: NAME=PktVol QUICK <ram:enter >ram:format",
          'echo "format rc $RC" >>ram:format', "copy ram:format WDH0:format"]
    if run:
        ss += run()
    else:
        for t in tests:
            log = t.key + ".pfs"
            ss += ["ram:pkt WDH0:%s PDH0: >ram:%s" % (t.key, log), "copy ram:%s WDH0:%s" % (log, log),
                   "delete ram:%s quiet" % log]      # (a machine with 1 or 2 MB needs the room)
        ss += ["pfsdoctor PDH0: CHECK NONINTERACTIVE >ram:doctor", "copy ram:doctor WDH0:doctor"]
    ss += ["wait 3", 'echo "done" >df0:result', ""]
    adf = pfsks.boot_disk("\n".join(ss), os.path.join(tooldir, "pfsdoctor"),
                          [(os.path.join(tooldir, "pfsformat"), "pfsformat")])
    hf = "hardfile2=rw,%s:%s,32,1,2,512,0,,uae%d"       # (the work disk is not an RDB disk)
    done = pfsks.run(hdf, adf, cancel=True, more=["-s", hf % ("WDH0", work, 1)])
    def get(name):
        try:
            data = xdf(work, ("type", name))
        except subprocess.CalledProcessError:
            return ""
        open(os.path.join(OUT, name + ".log"), "wb").write(data)
        return data.decode("latin-1")
    logs = {t.key: get(t.key + ".pfs") for t in tests} if not run else {}
    logs.update((n, get(n)) for n in fetch)
    return logs, get("format") + get("doctor"), done


def parse(t, log):
    """the log's lines against the chapter's expectations -> a result a
    line: None where the log ends or is not what was sent (nothing after
    that counts), SKIP for a line the script jumped over"""
    out, j, dead = [], 0, False
    lines = [l for l in log.splitlines() if l]
    for x in t.exp:
        if dead or j >= len(lines) or lines[j][:1] != x["kind"]:
            if not dead and j < len(lines) and (x.get("opt") or lines[j][:1] == "e"):
                out.append(SKIP if x.get("opt") else None)     # jumped over: by design, or after a failure
                continue
            out.append(None)
            dead = True
            continue
        f = lines[j].split(" ", 1)[1] if " " in lines[j] else ""
        j += 1
        try:
            if x["kind"] == "p":
                a, b = (int(h, 16) for h in f.split())
                out.append((a - (a >> 31 << 32), b))
            elif x["kind"] in ("c", "o", "g"):
                out.append(int(f, 16))
            elif x["kind"] == "d":
                out.append(bytes.fromhex(f))
            else:
                out.append(f)
        except ValueError:                  # a line cut short: nothing after it is believed
            out.append(None)
            dead = True
    return out


def show(r):
    if r is None:
        return "-"
    a, b = r
    return ("%d" % a if -2 <= a < 1 << 20 else "0x%08x" % (a & 0xFFFFFFFF)) + (" (%s)" % err(b) if a in (0, -1) and b in E else "")


def judge(t, got):
    """-> [dict(case, title, what, want, got, verdict)]"""
    rows = []
    def row(case, what, wanted, g, verdict):
        rows.append(dict(case=case[0], title=case[1], what=what, want=wanted, got=g, verdict=verdict))
    def checked(res):
        if res is None: return "PASS", "as expected"
        if isinstance(res, tuple): return "INFO", res[1]
        return "FAIL", res
    def run(fn, arg):
        try:
            return fn(arg)
        except Exception as e:              # an answer the check cannot even read
            return "unreadable answer (%s: %s)" % (type(e).__name__, e)
    for x, g in zip(t.exp, got):
        k = x["kind"]
        if k == "e" or g is SKIP:
            continue
        if g is None:
            if not x.get("quiet"):
                row(x["case"], x["what"], "", "-", "NORUN")
        elif k == "p":
            r1, r2 = x["r1"], x["r2"]
            ok1 = r1 is None or (g[0] != 0 if r1 == "T" else g[0] > 0 if r1 == "P" else g[0] == 0 if r1 == "F" else g[0] == r1)
            ok2 = r2 is None or g[1] == r2
            wanted = ("" if r1 is None else "not 0" if r1 == "T" else "above 0" if r1 == "P" else "0" if r1 == "F" else "%d" % r1) + (
                " (%s)" % err(r2) if r2 else "")
            unknown = g[0] in (0, -1) and g[1] in (209, 236) and r2 not in (209, 236)    # ACTION_NOT_KNOWN, NOT_IMPLEMENTED
            verdict = ("UNSUP" if unknown else "INFO") if r1 is None and r2 is None else \
                "PASS" if ok1 and ok2 else "UNSUP" if unknown else "FAIL"
            if not x["quiet"] or verdict in ("FAIL", "UNSUP"):
                row(x["case"], x["what"], wanted, show(g), verdict)
        elif k == "d":
            verdict, text = checked(run(x["check"], g))
            if not x["quiet"] or verdict == "FAIL":
                row(x["case"], x["what"], "", text, verdict)
        else:
            wanted = x.get("crc", x.get("value"))
            ok = g != 0 if k == "o" else wanted is None or g == wanted
            verdict = "INFO" if wanted is None and k != "o" else "PASS" if ok else "FAIL"
            if not x.get("quiet") or verdict == "FAIL":
                row(x["case"], x["what"], "" if wanted is None else "%x" % wanted, "%x" % g, verdict)
    for case, idx, fn, what in t.posts:
        if all(got[i] is not None for i in idx):
            verdict, text = checked(run(fn, [got[i] for i in idx]))
        else:
            verdict, text = "NORUN", "not reached"
        row(case, what, "", text, verdict)
    return rows


def main():
    args = sys.argv[1:]
    only = out_json = None
    if "--only" in args:
        i = args.index("--only"); only = args[i + 1].split(","); del args[i:i + 2]
    if "--json" in args:
        i = args.index("--json"); out_json = args[i + 1]; del args[i:i + 2]
    if not args:
        sys.exit(__doc__)
    os.environ.setdefault("PFSKS_WAIT", "2400")
    tests = [c() for c in CHAPTERS if not only or c.__name__ in only]
    logs, tools, done = boot(args[0], args[1] if len(args) > 1 else "pfs3aio", tests)
    result = dict(done=done, tools=tools, chapters=[], sent=sorted({x["action"] for t in tests for x in t.exp if x["kind"] == "p"}),
                  not_sent=NOT_SENT)
    bad = 0
    for t in tests:
        rows = judge(t, parse(t, logs[t.key]))
        result["chapters"].append(dict(key=t.key, title=t.title, rows=rows))
        n = {v: sum(r["verdict"] == v for r in rows) for v in ("PASS", "FAIL", "UNSUP", "INFO", "NORUN")}
        bad += n["FAIL"] + n["NORUN"]
        print("%s %-34s %s" % (t.key, t.title, " ".join("%s %d" % kv for kv in n.items() if kv[1])))
        for r in rows:
            if r["verdict"] in ("FAIL", "UNSUP", "NORUN"):
                print("   %-5s %-10s %s: got %s%s" % (r["verdict"], r["case"], r["what"], r["got"],
                                                       ", expected " + r["want"] if r["want"] else ""))
    img = open(os.path.join(OUT, "pfs.hdf"), "rb").read()
    try:
        host = pfscheck.Check(img[pfscheck.rdb_offset(img):]).run()
    except Exception as e:                  # an image the checker cannot read is a finding too
        host = ["host check cannot read the volume: %s" % e]
    result["host"] = host
    result["doctor"] = [l for l in tools.splitlines() if l.startswith(("ERROR", "DOCTOR ERROR", "WARNING", "format rc"))]
    print("pfspkt: %s; pfsdoctor: %s; host check: %s" % ("ran" if done else "HUNG", "; ".join(result["doctor"]) or "-",
                                                         "; ".join(host[:3]) or "clean"))
    for l in result["doctor"] + host[:20]:  # each on a line of its own: these are findings
        if "ERROR" in l or l in host:
            print(l if l.startswith(("ERROR", "DOCTOR ERROR")) else "ERROR " + l)
    if out_json:
        json.dump(result, open(out_json, "w"), indent=1)
    return 1 if bad or host or not done or any("ERROR" in l for l in result["doctor"]) else 0


if __name__ == "__main__":
    sys.exit(main())
