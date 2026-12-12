#!/usr/bin/env python3
"""What the main script decides without an emulator: which lines make a
check fail, and what of a review.json is taken into a report.

    python3 tests/test_checker.py
"""
import importlib.util, json, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("checker", os.path.join(ROOT, "pfs3-checker.py"))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

for line in ("full  DIFFERS: 1 2", "boot 3 HUNG", "  2 DOCTOR ERROR: out of memory", "ERROR bitmap", "pfsks: failed",
             "no result", "pfsperf: INCOMPLETE", "4096  ran  format rc 0; doctor: DOCTOR ERROR: out of memory; host check: clean", "  2 pfsks: no disk written to for 300 s, given up; the log's last line: x", "ch9 12 PASS 1 FAIL"):
    assert c.BAD.search(line), line
for line in ("comment79   as expected", "pfsks: ok", "  2 doctor after", "No errors found", "780 PASS", "  2 note: the first run stood still (Validating main 1528); this is the second"):
    assert not c.BAD.search(line), line

assert c.prose("a\nb\n\n- x\n- <y>") == "<p>a b</p><ul><li>x</li><li>&lt;y&gt;</li></ul>"

with tempfile.TemporaryDirectory() as run:
    os.mkdir(os.path.join(run, "packets"))
    json.dump(dict(checks=[dict(name="packets"), dict(name="ops")]), open(os.path.join(run, "summary.json"), "w"))
    json.dump(dict(chapters=[dict(key="ch9", rows=[dict(case="wprotect", what="delete", verdict="FAIL"),
                                                   dict(case="wprotect", what="read", verdict="PASS")])]),
              open(os.path.join(run, "packets", "result.json"), "w"))
    good = dict(check="packets", chapter="ch9", case="wprotect", what="delete", title="t", severity="data loss",
                assessment="a", evidence="e")
    good["class"] = "handler defect"
    def verdict(*fs, **top):
        json.dump(dict(dict(statement="s", findings=list(fs)), **top), open(os.path.join(run, "review.json"), "w"))
        return c.review(run)
    assert c.review(run) == (None, [])                                      # no review yet
    assert verdict(good)[1] == [] and verdict(good)[0]["statement"] == "s"
    assert verdict(dict(good, what="read"))[1]                              # a PASS row is no finding
    assert verdict(dict(good, severity="terrible"))[1]
    assert verdict(dict(good, **{"class": "bug"}))[1]
    assert verdict(dict(good, check="corpus"))[1]                           # a check the run has not
    assert verdict(dict(good, evidence=""))[1]
    assert verdict(dict(check="ops", title="t", severity="none", assessment="a", evidence="e", **{"class": "undecided"}))[1] == []
    assert verdict(good, statement=3)[1]
    assert verdict(dict(good, chapter={}))[1] and verdict(dict(good, check="ops", chapter=[]))[1]
    assert verdict(dict(good, reproduce=5))[1]
    open(os.path.join(run, "review.json"), "w").write("{")
    assert c.review(run)[1]

# a disk image made here: its RDB is read back, the handler whole, the partition found
sys.path.insert(0, os.path.join(ROOT, "lib"))
import pfsaio, pfscheck
handler = b"\x00\x00\x03\xf3" + bytes(range(256)) * 9 + b"$VER: test 12.3 "
disk = pfsaio.new_disk(handler)
(blk, dostype, ver, data), = pfsaio.handlers(disk)
assert (blk, dostype, ver) == (2, 0x50465303, (12, 3)) and data == handler + bytes(-len(handler) % 4)
assert pfscheck.part_block(disk) == 512 and pfscheck.rdb_offset(disk) == 2 * 4 * 63 * 512
assert all(pfsaio.summed(disk, b * 512) for b in range(3 + -(-len(handler) // pfsaio.DATA)))
print("ok")
