#!/usr/bin/env python3
"""Speed of a PFS3 handler, in one boot.

    python3 lib/pfsperf.py TOOLDIR [HANDLER] [--json FILE]

Each phase is a packet script (amiga/src/pkt.s) on a freshly formatted
PDH0:; amiga/src/tick.s reads the CIA time-of-day counter (50 a second)
before and after. The machine is emulated: the figures compare handlers,
machines and runs with each other, they are not what real hardware does.
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
os.environ.setdefault("BENCH_TAG", "perf")
import pfspkt
from pfspkt import T, BUF

N, CHUNKS, FILES = 190000, 20, 200


def phases():
    def seq(name, title, body):
        t = T(name, title)
        body(t)
        return t
    def write(t):
        f = t.open(0, "big", "FINDOUTPUT")
        t.emit("f @%d 1 %d" % (BUF, N))
        for _ in range(CHUNKS):
            t.p("WRITE", f, "@%d" % BUF, N)
        t.close(f)
    def read(t):
        f = t.open(0, "big")
        for _ in range(CHUNKS):
            t.p("READ", f, "@%d" % BUF, N)
        t.close(f)
    def seek(t):
        f = t.open(0, "big")
        for i in range(400):
            t.p("SEEK", f, (i * 7919 * 512) % (N * CHUNKS - 512), -1)
            t.p("READ", f, "@%d" % BUF, 512)
        t.close(f)
    def create(t):
        t.unlock(t.mkdir(0, "many"))
        for i in range(FILES):
            t.mkfile(0, "many/f%03d" % i, 1, 100)
    def scan(t):
        l = t.lock(0, "many")
        for _ in range(10):
            pfspkt.exall(t, l, 6, 8192, 12)
        t.unlock(l)
    def delete(t):
        for i in range(FILES):
            t.p("DELETE_OBJECT", 0, t.name("many/f%03d" % i))
        t.p("DELETE_OBJECT", 0, t.name("big"))
    mb = N * CHUNKS / 1e6
    return [seq("write", "write %.1f MB in %d writes" % (mb, CHUNKS), write),
            seq("read", "read them back", read),
            seq("seek", "400 seeks, 512 bytes read at each", seek),
            seq("create", "make %d files of 100 bytes" % FILES, create),
            seq("scan", "list the %d files 10 times (EXAMINE_ALL)" % FILES, scan),
            seq("delete", "delete the %d files and the large one" % FILES, delete)]


def main():
    args = sys.argv[1:]
    out_json = None
    if "--json" in args:
        i = args.index("--json"); out_json = args[i + 1]; del args[i:i + 2]
    if not args:
        sys.exit(__doc__)
    tests = phases()
    tick = pfspkt.pfsks.rb.build("tick")
    def lines():
        out = []
        for t in tests:
            out += ["ram:tick %s ram:ticks" % t.key, "ram:pkt WDH0:%s PDH0: >NIL:" % t.key]
        return out + ["ram:tick end ram:ticks", "copy ram:ticks WDH0:ticks"]
    logs, _, done = pfspkt.boot(args[0], args[1] if len(args) > 1 else "pfs3aio", tests,
                                run=lines,
                                files=[(tick, "tick")], fetch=["ticks"])
    at = [l.split() for l in logs["ticks"].splitlines() if len(l.split()) == 2]
    took = {at[i][0]: (int(at[i + 1][1]) - int(at[i][1])) / 50 for i in range(len(at) - 1)}
    rows = []
    print("%-44s %8s" % ("phase", "seconds"))
    for t in tests:
        p = took.get(t.key)
        rows.append(dict(key=t.key, title=t.title, pfs=p))
        print("%-44s %8s" % (t.title, "-" if p is None else "%.2f" % p))
    print("pfsperf: %s" % ("ran" if done and len(took) >= len(tests) else "INCOMPLETE"))
    if out_json:
        json.dump(dict(done=done, rows=rows), open(out_json, "w"), indent=1)
    return 0 if done and len(took) >= len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
