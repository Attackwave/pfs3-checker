#!/usr/bin/env python3
"""pfs3-checker: tests a PFS3 handler package for AmigaOS under an emulated
Kickstart and writes a report.

    ./pfs3-checker.py --install-tools          (the floppy tool and the assembler into tools/m68k)
    ./pfs3-checker.py --check-requirements
    ./pfs3-checker.py --check-all
    ./pfs3-checker.py --check-packets --check-perf [--package DIR|LHA] [--handler NAME]
    ./pfs3-checker.py --check-packets --machine A1200 --machine A1200,68030 --machine A600,,kick31-a600.rom
    ./pfs3-checker.py --create-report output/RUN (the report again, with the review of review.json)

Where things are:

    roms/        Kickstart ROMs (yours; by default the last by name with "1200"
                 in its name, else the first)
    workbench/   a Workbench 3.1 disk image (yours; the first *.adf)
    packages/    handler packages: directories or .lha archives; the last by
                 name is tested unless --package names one
    images/      the base volume (images/pfs.hdf; made on first use)
    output/      one directory a run: every check's result and raw logs,
                 summary.json, report.html, report.pdf, PROMPT.md, review.json
    lib/, amiga/ the checks and the Amiga programs they use; work/ scratch

The checks (each --check-NAME; --check-all runs them in this order):
"""
import argparse, datetime, hashlib, html, io, json, os, platform, re, shutil, subprocess, sys, tarfile, time, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import emu, pfsaio

# name, title, what it covers, the command (see command()), minutes it takes about
CHECKS = [
    ("packets", "DOS packet interface",
     "Every packet the handler answers, sent directly: volume identity, locks and paths, file I/O, directories, "
     "metadata, links, record locks and notification, a full volume, volume control. Each answer against the "
     "AmigaDOS specification.", 2),
    ("perf", "Speed",
     "Sequential write and read, seeks, many small files, directory listing, delete: seconds per phase "
     "on the emulated disk.", 1),
    ("tools", "Format and tools",
     "pfsformat with 512, 1024, 2048 and 4096 byte blocks; the options of pfsformat, setfnsize, setdeldir, "
     "setlargefile, pfsupdate and pfsdoctor INFO, each with its return code.", 6),
    ("ops", "Everyday operations from the shell",
     "Comments, long names, protection bits, rename, links, deep trees, many files, the deleted-files directory, "
     "a full disk: AmigaDOS commands and their return codes.", 15),
    ("clean", "A filled volume read and written",
     "Every file of the base volume read, files written and deleted, pfsdoctor CHECK before and after.", 4),
    ("update", "Handler update in the RDB",
     "pfsupdate puts the handler into the disk's RDB and takes it back, over four boots.", 3),
    ("corpus", "Damaged volumes",
     "27 volumes with one structure damaged each: what the handler still reads, what pfsdoctor REPAIR saves.", 45),
    ("big", "Large volumes",
     "Volumes of 6 GB and 110 GB (sparse files): formatted, used and checked. On a 68030 with 64 MB whatever "
     "the machine of the run: pfsdoctor needs the memory for the bitmap.", 20),
]
NAMES = [c[0] for c in CHECKS]
__doc__ += "".join("\n    %-8s %s (about %d min)" % (c[0], c[1], c[3]) for c in CHECKS) + "\n"
BAD = re.compile(r"\b(DIFFERS|HUNG|FAIL|NORUN|INCOMPLETE|failed|Traceback|no result|given up|DOCTOR ERROR)\b|^\s*\d*\s*ERROR", re.M)
CLASSES = ("handler defect", "documented limit", "test fault", "follow-up", "undecided")     # (in the report's order)
SEVERITIES = ("data loss", "wrong result", "wrong error code", "missing feature", "none")


def sha(path, algo="sha256"):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def tool(name):
    return shutil.which(name)


def browser():
    return next((b for b in ("chromium", "chromium-browser", "google-chrome", "chrome") if tool(b)), None)


def package(arg):
    """-> the directory of the package under test (an archive is unpacked into work/)"""
    if not arg:
        found = sorted(os.path.join("packages", n) for n in (os.listdir("packages") if os.path.isdir("packages") else [])
                       if os.path.isdir(os.path.join("packages", n)) or n.lower().endswith(".lha"))
        if not found:
            return None
        arg = ([f for f in found if os.path.isdir(f)] or found)[-1]     # the last by name, a directory before an archive
    if os.path.isdir(arg):
        return arg
    if not os.path.isfile(arg) or not tool("lha"):
        return None                         # (the requirements say what is missing)
    out = os.path.join("work", "package", os.path.splitext(os.path.basename(arg))[0])
    shutil.rmtree(out, True)
    os.makedirs(out)
    subprocess.run(["lha", "xqw=" + out, arg], check=True)
    inner = [os.path.join(out, n) for n in os.listdir(out)]
    return inner[0] if len(inner) == 1 and os.path.isdir(inner[0]) else out


# --- the tools -------------------------------------------------------------------

M68K = "https://github.com/Attackwave/m68k/releases"


def install_tools(version):
    """m68k-floppy and m68k-asm of a release ("latest" or a tag such as
    v2.11.0) into tools/m68k, the archive checked against the release's
    SHA256SUMS"""
    osname = {"Linux": "linux", "Darwin": "macos"}.get(platform.system())
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    if not osname or not arch:
        sys.exit("no m68k release for %s %s" % (platform.system(), platform.machine()))
    def get(url):
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read(), r.geturl()
    if version == "latest":                 # the release page redirects to .../tag/vX.Y.Z
        version = get(M68K + "/latest")[1].rsplit("/", 1)[1]
    name = "m68k-%s-%s-%s.tar.gz" % (version.lstrip("v"), osname, arch)
    base = "%s/download/%s/" % (M68K, version)
    data, sums = get(base + name)[0], get(base + "SHA256SUMS")[0].decode()
    want = next((l.split()[0] for l in sums.splitlines() if l.split()[1:] == [name]), None)
    if hashlib.sha256(data).hexdigest() != want:
        sys.exit("%s: checksum is not the one in SHA256SUMS" % name)
    out = os.path.join("tools", "m68k")
    os.makedirs(out, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar.getmembers():
            n = os.path.basename(m.name)
            if m.isfile() and n in ("m68k-floppy", "m68k-asm", "LICENSE"):
                open(os.path.join(out, n), "wb").write(tar.extractfile(m).read())
                if n != "LICENSE":
                    os.chmod(os.path.join(out, n), 0o755)
    print("m68k %s (%s %s) in %s" % (version, osname, arch, out))


# --- requirements --------------------------------------------------------------

def requirements(pkg, handler):
    """-> [(what, ok, needed, detail)]"""
    rows = []
    def add(what, ok, needed, detail):
        rows.append((what, bool(ok), needed, detail))
    add("Python 3.8 or newer", sys.version_info >= (3, 8), True, platform.python_version())
    amiberry = tool("amiberry")
    ver = subprocess.run([amiberry, "--version"], capture_output=True, text=True).stdout.splitlines()[0] if amiberry else ""
    add("amiberry (the emulator)", amiberry, True, ver or "not on the PATH: https://amiberry.com")
    add("m68k-floppy (floppy image tool)", os.access(emu.FLOPPY, os.X_OK), True,
        emu.FLOPPY if os.access(emu.FLOPPY, os.X_OK) else "./pfs3-checker.py --install-tools")
    bins = [n for n in ("pkt", "tick", "iconstub", "pfsfmt") if not os.path.exists(os.path.join("amiga", "bin", n))]
    add("Amiga helper programs (amiga/bin)", not bins or os.access(emu.ASM, os.X_OK), True,
        "missing %s and no assembler %s" % (bins, emu.ASM) if bins else "present")
    add("m68k-asm (only to rebuild amiga/bin)", os.access(emu.ASM, os.X_OK), False, emu.ASM)
    rom = os.path.exists(emu.ROM)
    size = os.path.getsize(emu.ROM) if rom else 0
    add("Kickstart ROM in roms/", rom and size in (262144, 524288, 1048576), True,
        "%s, %d bytes, sha1 %s" % (emu.ROM, size, sha(emu.ROM, "sha1")) if rom else "none found: put at least one Kickstart ROM (*.rom, Kickstart 2.04 or newer; an A1200 ROM for the default machine) into roms/")
    wb = os.path.exists(emu.WB)
    cmds = ""
    if wb and os.access(emu.FLOPPY, os.X_OK):
        try:
            cmds = emu.floppy(emu.WB, "--list", "C").decode("latin-1")
        except subprocess.CalledProcessError:
            pass
    need = [c for c in ("Dir", "List", "Copy", "Delete", "Type", "Execute", "Wait") if cmds and c.lower() not in cmds.lower()]
    add("Workbench disk in workbench/", wb and not need, True,
        (emu.WB + (", without C/" + ", C/".join(need) if need else "")) if wb else "none found: put one Workbench 3.1 disk image (*.adf, the disk with the C directory) into workbench/")
    if pkg:
        miss = [n for n in (handler, "pfsdoctor", "pfsformat", "pfsupdate", "setfnsize", "setdeldir", "setlargefile")
                if not os.path.exists(os.path.join(pkg, n))]
        add("handler package", not miss, True, pkg + (", without " + ", ".join(miss) if miss else ""))
    else:
        add("handler package", False, True, "none found: put the package to test (a directory or an .lha; with lha installed) "
                                            "into packages/, or name it with --package")
    add("lha (only for .lha packages)", tool("lha"), False, tool("lha") or "not on the PATH")
    add("Chromium or Chrome (only for report.pdf)", browser(), False, browser() or "without it the report stays HTML")
    add("base volume images/pfs.hdf", os.path.exists("images/pfs.hdf"), False,
        "present" if os.path.exists("images/pfs.hdf") else "made on first use from the package and the Workbench disk")
    return rows


def show_requirements(rows):
    for what, ok, needed, detail in rows:
        print("%-8s %-42s %s" % ("ok" if ok else "MISSING" if needed else "optional", what, detail))
    bad = [r for r in rows if r[2] and not r[1]]
    print("\n%s" % ("All requirements are met." if not bad else
                    "%d requirement(s) missing. You supply the Kickstart ROM, the Workbench disk and the handler package "
                    "yourself;\nthey are copyrighted and not part of this kit. See README.md." % len(bad)))
    return not bad


# --- running -------------------------------------------------------------------

def command(name, pkg, handler, hdf, out):
    py, j = [sys.executable], os.path.join(out, "result.json")
    doctor = os.path.join(pkg, "pfsdoctor")
    return {
        "packets": [py + ["lib/pfspkt.py", pkg, handler, "--json", j]],
        "perf": [py + ["lib/pfsperf.py", pkg, handler, "--json", j]],
        "tools": [py + ["lib/pfstools.py", pkg]],
        "ops": [py + ["lib/pfsops.py", doctor, pkg]],
        "clean": [py + ["lib/pfsks.py", os.path.join(out, "clean.hdf"), "--doctor", doctor]],
        "update": [py + ["lib/pfsupd.py", pkg, handler]],
        "corpus": [py + ["lib/pfscorpus.py", "make"], py + ["lib/pfscorpus.py", "doctor", doctor]],
        "big": [py + ["lib/pfsbig.py", doctor]],
    }[name]


def machines(specs):
    """--machine MODEL[,CPU[,ROM]] -> [(label, model, cpu, rom)]; none given:
    an A1200 with emu.ROM"""
    out = []
    for spec in specs or ["A1200"]:
        model, cpu, rom = (spec.split(",") + ["", ""])[:3]
        rom = (rom if os.path.exists(rom) else os.path.join("roms", rom)) if rom else emu.ROM
        if not os.path.exists(rom):
            sys.exit("--machine %s: no ROM %s" % (spec, rom))
        label = "-".join(x for x in (model, cpu, os.path.splitext(os.path.basename(rom))[0]) if x)
        out.append((re.sub(r"[^A-Za-z0-9._-]", "_", label), model, cpu, rom))
    return out


def boots(env, hdf):
    """whether the machine gets as far as a start-up sequence at all"""
    script = os.path.join("work", "probe-startup")
    open(script, "w").write('echo "probe" >df0:log\necho "done" >df0:result\n')
    p = subprocess.run([sys.executable, "lib/pfsks.py", hdf, "--script", script],
                       env=dict(env, PFSKS_WAIT="240", BENCH_TAG="probe"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p.returncode == 0


def run_check(name, pkg, handler, base, run_dir, machine):
    out = os.path.join(run_dir, name)
    os.makedirs(os.path.join(out, "raw"), exist_ok=True)
    # the volume the check starts from: the base with the handler under test
    # in its RDB (update: the base as it is, the package's tool brings the handler)
    hdf = os.path.abspath(os.path.join("work", "base-under-test.hdf"))
    img = bytearray(open(base, "rb").read())
    if name != "update":
        pfsaio.put_handler(img, open(os.path.join(pkg, handler), "rb").read())
    open(hdf, "wb").write(img)
    if name == "clean":
        shutil.copy(hdf, os.path.join(out, "clean.hdf"))
    env = dict(machine, PFS_HDF=hdf, BENCH_TAG=name, PFS_HANDLER=handler, PFSKS_WAIT=os.environ.get("PFSKS_WAIT", "3000"))
    start, text, rc = time.time(), "", 0
    for cmd in command(name, pkg, handler, hdf, out):
        p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        text += p.stdout
        rc = rc or p.returncode
        if rc:                              # (what follows would work on what an earlier run left)
            break
    took = time.time() - start
    open(os.path.join(out, "stdout.txt"), "w").write(text)
    for folder, _, files in os.walk("work"):            # what the run left: its logs
        if os.sep + "xdg" in folder:
            continue
        for f in files:
            src = os.path.join(folder, f)
            if f.endswith((".log", ".txt", ".png")) and os.path.getmtime(src) >= start:
                dst = os.path.join(out, "raw", os.path.relpath(src, "work").replace(os.sep, "_"))
                shutil.copy(src, dst)
    if os.path.exists(os.path.join(out, "clean.hdf")):
        os.remove(os.path.join(out, "clean.hdf"))
    res = judged(dict(name=name, exit=rc, seconds=round(took), stdout="stdout.txt"), text)
    json.dump(res, open(os.path.join(out, "check.json"), "w"), indent=1)
    return res


def judged(res, text):
    """a check's status from its exit code and the lines of its output that are findings"""
    marked = [l.strip()[:200] for l in text.splitlines() if BAD.search(l)]
    return dict(res, status="fail" if res["exit"] or marked else "pass", findings=marked[:200])


def rejudge(run_dir):
    """the same for a finished run, from its stored output: a report made
    again reads it with the pattern of the version that makes it"""
    path = os.path.join(run_dir, "summary.json")
    s = json.load(open(path))
    for i, c in enumerate(s["checks"]):
        out = os.path.join(run_dir, c["name"], "stdout.txt")
        if os.path.exists(out):
            s["checks"][i] = judged(c, open(out, errors="replace").read())
            json.dump(s["checks"][i], open(os.path.join(run_dir, c["name"], "check.json"), "w"), indent=1)
    json.dump(s, open(path, "w"), indent=1)


# --- the report ----------------------------------------------------------------

CSS = """
@page { size: A4; margin: 16mm 14mm; }
body { font: 10pt/1.4 "DejaVu Sans", Helvetica, Arial, sans-serif; color: #1a1a1a; max-width: 980px; margin: 2em auto; padding: 0 1em; }
h1 { font-size: 20pt; margin: 0 0 .2em; } h2 { font-size: 14pt; margin: 1.6em 0 .4em; border-bottom: 2px solid #333; page-break-after: avoid; }
h3 { font-size: 11pt; margin: 1.2em 0 .3em; page-break-after: avoid; } p { margin: .4em 0; }
table { border-collapse: collapse; width: 100%; margin: .5em 0; font-size: 8.5pt; }
th, td { border: 1px solid #bbb; padding: 2px 5px; text-align: left; vertical-align: top; overflow-wrap: break-word; }
th { background: #eee; white-space: nowrap; } tr { page-break-inside: avoid; }
pre { font: 7.5pt/1.25 "DejaVu Sans Mono", monospace; background: #f6f6f6; border: 1px solid #ddd; padding: 6px; white-space: pre-wrap; overflow-wrap: anywhere; }
.PASS, .pass { color: #0a6b2d; font-weight: bold; } .FAIL, .fail, .NORUN { color: #b00020; font-weight: bold; }
.UNSUP { color: #a35a00; font-weight: bold; } .INFO, .notrun { color: #555; }
.meta td:first-child { width: 22%; background: #f3f3f3; } .small { font-size: 8pt; color: #555; }
.statement { border: 2px solid #333; padding: .6em 1em; margin: 1em 0; }
"""


def esc(x):
    return html.escape(str(x))


def table(head, rows):
    out = ["<table>", "<tr>" + "".join("<th>%s</th>" % esc(h) for h in head) + "</tr>"]
    for r in rows:
        out.append("<tr>" + "".join(
            "<td%s>%s</td>" % (' class="%s"' % esc(c) if c in ("PASS", "FAIL", "UNSUP", "INFO", "NORUN", "pass", "fail") else "", esc(c))
            for c in r) + "</tr>")
    return "\n".join(out + ["</table>"])


def packets_html(res, assessed):
    """assessed: {(chapter, case, check): a finding of review.json}"""
    out, counts = [], []
    for ch in res["chapters"]:
        n = {v: sum(r["verdict"] == v for r in ch["rows"]) for v in ("PASS", "FAIL", "UNSUP", "INFO", "NORUN")}
        counts.append([ch["key"], ch["title"]] + [n[v] or "" for v in n])
    out.append(table(["", "Chapter", "PASS", "FAIL", "UNSUP", "INFO", "NORUN"], counts))
    out.append("<p class=small>PASS: the answer is the specified one. FAIL: it is not. UNSUP: the handler does not "
               "implement the packet. INFO: nothing is specified, the answer is recorded. NORUN: not reached.</p>")
    out.append("<p>After all chapters: pfsdoctor CHECK: %s; independent host check of the image: %s.</p>" % (
        esc("; ".join(res["doctor"]) or "no output"), esc("; ".join(res["host"][:5]) or "clean")))
    head = ["Case", "Check", "Expected", "Answered", "Verdict"]
    def rows_of(ch, keep):
        return [[r["case"], r["what"], r["want"], r["got"], r["verdict"]] for r in ch["rows"] if keep(r)]
    out.append("<h3>Findings: every check that is not PASS or INFO</h3>")
    for ch in res["chapters"]:
        rows = [r for r in ch["rows"] if r["verdict"] in ("FAIL", "UNSUP", "NORUN")]
        if rows:
            out.append("<h3>%s: %s</h3>" % (esc(ch["key"]), esc(ch["title"])) + table(head + ["Review"], [
                [r["case"], r["what"], r["want"], r["got"], r["verdict"],
                 assessed.get((ch["key"], r["case"], r["what"]), {}).get("class", "")] for r in rows]))
    out.append("<h3>Packets sent</h3><p>%s</p>" % esc(", ".join("ACTION_" + a for a in res["sent"] if a != "UNKNOWN")))
    out.append("<h3>Packets not sent</h3>" + table(["Packets", "Why"], sorted(res["not_sent"].items())))
    out.append("<h3>All checks</h3>")
    for ch in res["chapters"]:
        titles = {}
        for r in ch["rows"]:
            titles.setdefault(r["case"], r["title"])
        rows = rows_of(ch, lambda r: True)
        out.append("<h3>%s: %s</h3>" % (esc(ch["key"]), esc(ch["title"])))
        out.append("<p class=small>%s</p>" % "<br>".join("<b>%s</b>: %s" % (esc(k), esc(v)) for k, v in titles.items() if k))
        out.append(table(head, rows))
    return "\n".join(out)


def perf_html(res):
    rows = [[r["title"], "-" if r["pfs"] is None else "%.2f" % r["pfs"]] for r in res["rows"]]
    return table(["Phase", "Seconds"], rows) + \
        "<p class=small>Emulated machine and disk: the figures compare handlers, machines and runs with each other, " \
        "they are not real hardware's.</p>"


def findings(run_dir):
    """every finding of the packet check: [(chapter, case, check)]"""
    j = os.path.join(run_dir, "packets", "result.json")
    if not os.path.exists(j):
        return []
    return [(ch["key"], r["case"], r["what"]) for ch in json.load(open(j))["chapters"] for r in ch["rows"]
            if r["verdict"] in ("FAIL", "UNSUP", "NORUN")]


def review(run_dir):
    """the run's review.json, checked -> (the review or None, what is wrong with it).
    The file is somebody's reading of the results: nothing of it is believed
    that the results do not hold."""
    path = os.path.join(run_dir, "review.json")
    if not os.path.exists(path):
        return None, []
    try:
        r = json.load(open(path))
    except (ValueError, RecursionError) as e:
        return None, ["review.json is not JSON: %s" % e]
    if not isinstance(r, dict) or not isinstance(r.get("statement"), str) or not isinstance(r.get("findings", []), list):
        return None, ['review.json: an object with "statement" (a text) and "findings" (a list) is expected']
    known, checks, bad = set(findings(run_dir)), {c["name"] for c in json.load(open(os.path.join(run_dir, "summary.json")))["checks"]}, []
    for i, f in enumerate(r.get("findings", [])):
        at = "review.json: finding %d" % (i + 1)
        if not isinstance(f, dict) or not all(isinstance(f.get(k), str) and f[k] for k in ("check", "title", "class", "severity", "assessment", "evidence")):
            bad.append(at + ": check, title, class, severity, assessment and evidence are texts and none is empty"); continue
        if not all(isinstance(f.get(k, ""), str) for k in ("chapter", "case", "what", "reproduce")):
            bad.append(at + ": chapter, case, what and reproduce are texts where given"); continue
        if f["class"] not in CLASSES: bad.append("%s: class %r is none of %s" % (at, f["class"], ", ".join(CLASSES)))
        if f["severity"] not in SEVERITIES: bad.append("%s: severity %r is none of %s" % (at, f["severity"], ", ".join(SEVERITIES)))
        if f["check"] not in checks: bad.append("%s: the run has no check %r" % (at, f["check"]))
        if f["check"] == "packets" and (f.get("chapter"), f.get("case"), f.get("what")) not in known:
            bad.append("%s: packets/result.json has no finding with chapter %r, case %r, what %r" % (at, f.get("chapter"), f.get("case"), f.get("what")))
    return (None, bad) if bad else (r, [])


def prose(text):
    """paragraphs apart by an empty line, lines with "- " a list -> HTML"""
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if lines and all(l.startswith("- ") for l in lines):
            out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % esc(l[2:]) for l in lines))
        elif lines:
            out.append("<p>%s</p>" % esc(" ".join(lines)))
    return "".join(out)


def review_html(run_dir, r, bad):
    if bad:
        return "<p class=FAIL>review.json was not taken into the report:</p><ul>%s</ul>" % "".join("<li>%s</li>" % esc(b) for b in bad)
    if not r:
        return "<p><i>No review of this run yet (PROMPT.md in the run's directory says how one is written).</i></p>"
    fs = sorted(r.get("findings", []), key=lambda f: (CLASSES.index(f["class"]), SEVERITIES.index(f["severity"])))
    out = ['<div class="statement">%s</div>' % prose(r["statement"]),
           "<p class=small>This section is a reviewer's reading of the results (review.json%s); the sections after "
           "it are the results themselves.</p>" % (", by " + esc(r["reviewer"]) if isinstance(r.get("reviewer"), str) else "")]
    for cls in CLASSES:
        rows = [f for f in fs if f["class"] == cls]
        if rows:
            out.append("<h3>%s (%d)</h3>" % (esc(cls.capitalize()), len(rows)) + table(
                ["Finding", "Severity", "Assessment", "Evidence", "To reproduce"],
                [["%s (%s)" % (f["title"], " ".join(filter(None, [f["check"], f.get("chapter"), f.get("case")]))),
                  f["severity"], f["assessment"], f["evidence"], f.get("reproduce", "")] for f in rows]))
    left = set(findings(run_dir)) - {(f.get("chapter"), f.get("case"), f.get("what")) for f in fs}
    if left:
        out.append("<p>%d finding(s) of the packet check have no assessment: %s.</p>" % (
            len(left), esc("; ".join("%s %s: %s" % k for k in sorted(left)))))
    if isinstance(r.get("not_covered"), str):
        out.append("<h3>Not covered by this run</h3>" + prose(r["not_covered"]))
    return "\n".join(out)


def report(run_dir):
    s = json.load(open(os.path.join(run_dir, "summary.json")))
    done = {c["name"]: c for c in s["checks"]}
    rev, bad = review(run_dir)
    for b in bad:
        print("  " + b)
    assessed = {(f.get("chapter"), f.get("case"), f.get("what")): f for f in (rev or {}).get("findings", [])}
    out = ["<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>pfs3-checker: %s</title><style>%s</style></head><body>"
           % (esc(s["package"]), CSS),
           "<h1>PFS3 handler test report</h1><p>%s, handler <b>%s</b>, %s</p>" % (esc(s["package"]), esc(s["handler"]), esc(s["date"]))]
    out.append("<h2>1. Subject and setup</h2>" + table(["", ""], [
        ["Package", s["package"]], ["Build note", s["build"]],
        ["Handler under test", "%s, %d bytes, %s, sha256 %s" % (s["handler"], s["handler_size"], s["handler_version"], s["handler_sha256"])],
        ["Machine", "emulated %s%s, hard disk on %s (%s); no real hardware" % (
            s.get("model", "A1200"), ", CPU " + s["cpu"] if s.get("cpu") else "", s.get("controller", "ide0"), s["emulator"])],
        ["Kickstart", "%s, sha1 %s" % (s["rom"], s["rom_sha1"])], ["Workbench disk", s["workbench"]],
        ["Base volume", s["base"]], ["Host", s["host"]], ["pfs3-checker", s["checker"]], ["Floppy tool", s.get("tools", "")]]).replace("<table>", '<table class="meta">'))
    out.append("<h2>2. Summary</h2>" + table(["Check", "What it covers", "Result", "Time"], [
        [c[1], c[2], done[c[0]]["status"] if c[0] in done else "not run",
         "%d min %02d s" % divmod(done[c[0]]["seconds"], 60) if c[0] in done else ""] for c in CHECKS]))
    out.append("<p class=small>&ldquo;fail&rdquo; means at least one finding in that check, listed in its section; "
               "it is a pointer to read there, not a judgement of the handler.</p>")
    out.append("<h2>3. Review</h2>" + review_html(run_dir, rev, bad))
    for i, (name, title, what, _) in enumerate(CHECKS):
        if name not in done:
            continue
        c = done[name]
        out.append("<h2>%d. %s</h2><p>%s</p><p>Result: <span class=%s>%s</span> (exit code %d, %d s). Raw logs: <code>%s/raw/</code></p>"
                   % (i + 4, esc(title), esc(what), c["status"], c["status"], c["exit"], c["seconds"], name))
        j = os.path.join(run_dir, name, "result.json")
        res = json.load(open(j)) if os.path.exists(j) else None
        if name == "packets" and res:
            out.append(packets_html(res, assessed))
        elif name == "perf" and res:
            out.append(perf_html(res))
        else:
            if c.get("findings"):
                out.append("<h3>Lines that count as findings (%d)</h3>" % len(c["findings"]) + table(["Line"], [[l] for l in c["findings"]]))
            text = open(os.path.join(run_dir, name, "stdout.txt"), errors="replace").read()
            text = "\n".join(l for l in text.splitlines() if l.strip(".") and not l.startswith("Assembled"))
            out.append("<pre>%s</pre>" % esc(text[-60000:]))
    out.append("<h2>Limits of this report</h2><ul><li>The machine is emulated; timing, real controllers and real "
               "media are not covered.</li><li>One machine a report (section 1); other Kickstart versions and CPUs "
               "only where a run was made for them.</li><li>Power loss during a write is not tested: the emulator hands writes to the "
               "image file in its own order.</li><li>Packets are sent with valid arguments; pointers to nowhere are "
               "not sent (no AmigaOS filesystem survives them).</li></ul></body></html>")
    path = os.path.join(run_dir, "report.html")
    open(path, "w").write("\n".join(out))
    return path


def pdf(run_dir):
    b = browser()
    if not b:
        return None
    out = os.path.abspath(os.path.join(run_dir, "report.pdf"))
    subprocess.run([b, "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer", "--print-to-pdf=" + out,
                    "file://" + os.path.abspath(os.path.join(run_dir, "report.html"))],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    return out if os.path.exists(out) else None


def prompt(run_dir):
    text = """# Review prompt for the run in `%(run)s`

You are reviewing an automated test run of a PFS3 filesystem handler for AmigaOS
(pfs3-checker). Work only from the files in `%(run)s`; do not run the tests again.

Files:
- `summary.json`: package, handler, environment, every check with its status.
- `<check>/stdout.txt`, `<check>/check.json`: what each check printed and how it ended.
- `<check>/result.json` (packets, perf): every single check with the expected answer,
  the handler's answer, the verdict.
- `<check>/raw/`: the logs from inside the emulated machine (packet logs are lines of
  `p RES1 RES2` in hex, in the order of the script of the same name).

Tasks:
1. Cross-check. For every FAIL, UNSUP and NORUN in `packets/result.json`, and for every
   line with DIFFERS, HUNG, ERROR, "given up" or a non-zero exit in the other checks
   (`findings` in each `check.json` lists them), find the
   evidence in the raw logs and decide its class:
   %(classes)s
   ("test fault": the expectation is wrong; "follow-up": it only fails because an
   earlier step did.)
2. Give each one a severity: %(severities)s
   (data loss first; "none" for what is not a defect).
3. Write `%(run)s/review.json`, and nothing else:

   {
     "reviewer": "who wrote this",
     "statement": "The final statement: at most one page, plain language. Paragraphs apart by an empty line; lines beginning with '- ' make a list.",
     "findings": [
       {
         "check": "packets",
         "chapter": "ch9", "case": "wprotect", "what": "delete",
         "title": "one line naming the finding",
         "class": "handler defect",
         "severity": "data loss",
         "assessment": "what was sent, what came back, what should have come back, and why this class",
         "evidence": "the file in the run (and the line) that shows it",
         "reproduce": "how to see it by hand on an Amiga (optional)"
       }
     ],
     "not_covered": "what the run does not cover: every check with the status 'not run', and the limits named in the report"
   }

   For a finding of the packet check, `chapter`, `case` and `what` are copied exactly from
   its row in `packets/result.json` (`key` of the chapter, `case`, `what`); for the other
   checks they are left out. One entry a finding; every FAIL, UNSUP and NORUN gets one.
4. Make the report: `%(make)s`
   It prints what it does not accept in `review.json`; correct that and run it again.

Rules: change no other file. Quote numbers exactly as they are in the files. No claim
without a file of the run behind it; what cannot be decided from the files is "undecided".
""" % dict(run=run_dir, classes=", ".join(CLASSES), severities=", ".join(SEVERITIES), make="./pfs3-checker.py --create-report " + run_dir)
    open(os.path.join(run_dir, "PROMPT.md"), "w").write(text)
    return text


# --- main ----------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check-requirements", action="store_true", help="what is installed and what is missing; runs nothing")
    ap.add_argument("--install-tools", nargs="?", const="latest", metavar="VERSION",
                    help="fetch m68k-floppy and m68k-asm into tools/m68k: the latest release, or a tag such as v2.11.0")
    ap.add_argument("--check-all", action="store_true", help="every check")
    for name, title, _, mins in CHECKS:
        ap.add_argument("--check-" + name, action="store_true", help="%s (about %d min)" % (title, mins))
    ap.add_argument("--package", help="the package under test: a directory or an .lha (default: the last by name in packages/)")
    ap.add_argument("--handler", default="pfs3aio", help="the handler file of the package to test (default: pfs3aio)")
    ap.add_argument("--machine", action="append", metavar="MODEL[,CPU[,ROM]]",
                    help="the machine: an Amiberry model (A1200, A600, A4000, ...), another CPU than the model's (68000 .. 68060), "
                         "a ROM of roms/ (default: an A1200 with the last ROM by name that has 1200 in its name); several run one after the other")
    ap.add_argument("--base", default=os.path.join("images", "pfs.hdf"), help="the base volume (default: images/pfs.hdf, made if missing)")
    ap.add_argument("--output", help="the run's directory (default: output/PACKAGE-HANDLER-DATE)")
    ap.add_argument("--create-report", metavar="RUN", help="make report.html and report.pdf of a finished run again, "
                                                           "with the review of its review.json if there is one (see PROMPT.md)")
    a = ap.parse_args()

    if a.install_tools:
        install_tools(a.install_tools)
        return 0
    if a.create_report:                     # a run, or a run of several machines
        if not os.path.isdir(a.create_report):
            sys.exit("no directory " + a.create_report)
        runs = [d for d in [a.create_report] + sorted(os.path.join(a.create_report, n) for n in os.listdir(a.create_report))
                if os.path.isfile(os.path.join(d, "summary.json")) and json.load(open(os.path.join(d, "summary.json")))["checks"]]
        for d in runs:
            rejudge(d)
            prompt(d)
            print(report(d))
            print(pdf(d) or "no Chromium or Chrome: no report.pdf")
        if not runs:
            print("no finished run in " + a.create_report)
        return 0 if runs and not any(review(d)[1] for d in runs) else 1

    pkg = package(a.package)
    reqs = requirements(pkg, a.handler)
    wanted = [n for n in NAMES if a.check_all or getattr(a, "check_" + n)]
    if a.check_requirements or not wanted:
        ok = show_requirements(reqs)
        if not wanted and not a.check_requirements:
            print("\nNothing to do: name --check-all or one of --check-" + ", --check-".join(NAMES))
        return 0 if ok else 1
    if any(needed and not ok for _, ok, needed, _ in reqs):
        show_requirements(reqs)
        return 1

    os.makedirs("work", exist_ok=True)
    import fcntl                            # the checks share work/: two runs at once destroy each other's volumes
    lock = open("work/.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another run is using work/; wait for it to end")
    if not os.path.exists(a.base):
        print("making the base volume %s ..." % a.base, flush=True)
        os.makedirs(os.path.dirname(a.base) or ".", exist_ok=True)
        if subprocess.run([sys.executable, "lib/mkbase.py", a.base, pkg, a.handler], env=dict(os.environ, BENCH_TAG="base")).returncode:
            print("the base volume is not clean; see above")
            return 1
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    top = a.output or os.path.join("output", "%s-%s-%s" % (os.path.basename(pkg.rstrip("/")), a.handler, stamp))
    hfile = os.path.join(pkg, a.handler)
    ver = re.search(rb"\$VER: ([^\0\n]*)", open(hfile, "rb").read())
    build = os.path.join(pkg, "Build.txt")
    git = subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip() if tool("git") else ""
    todo = machines(a.machine)
    print("package %s, handler %s (%s)\nresults in %s" % (os.path.basename(pkg.rstrip("/")), a.handler,
                                                          ver.group(1).decode("latin-1").strip() if ver else "no $VER", top))
    runs = []
    for label, model, cpu, rom in todo:
        run_dir = os.path.join(top, label) if len(todo) > 1 else top
        os.makedirs(run_dir, exist_ok=True)
        machine = dict(os.environ, PFS_MODEL=model, PFS_CPU=cpu, PFS_ROM=rom)
        summary = dict(
            package=os.path.basename(pkg.rstrip("/")), handler=a.handler, date=stamp,
            build=open(build, errors="replace").read().strip() if os.path.exists(build) else "no Build.txt",
            handler_size=os.path.getsize(hfile), handler_sha256=sha(hfile),
            handler_version=ver.group(1).decode("latin-1").strip() if ver else "no $VER",
            emulator=next(r[3] for r in reqs if r[0].startswith("amiberry")), model=model, cpu=cpu,
            controller="ide0" if model.upper() in ("A600", "A1200", "A4000") else "uae0",
            rom=os.path.basename(rom), rom_sha1=sha(rom, "sha1"), workbench=os.path.basename(emu.WB),
            base="%s, sha256 %s" % (a.base, sha(a.base)), host="%s, Python %s" % (platform.platform(), platform.python_version()),
            checker=git or "unversioned", tools=emu.floppy("--version").decode().strip(), checks=[])
        runs.append((label, run_dir, summary))
        print("\nmachine %s" % label, flush=True)
        summary["boots"] = boots(machine, os.path.abspath(a.base))
        json.dump(summary, open(os.path.join(run_dir, "summary.json"), "w"), indent=1)
        if not summary["boots"]:
            print("  does not reach a start-up sequence (this ROM in this model, or no shell of Kickstart 2.04 or newer): skipped")
            continue
        for name in wanted:
            print("  %-8s ..." % name, end=" ", flush=True)
            res = run_check(name, pkg, a.handler, a.base, run_dir, machine)
            summary["checks"].append(res)
            json.dump(summary, open(os.path.join(run_dir, "summary.json"), "w"), indent=1)
            print("%s (%d min %02d s)" % ((res["status"],) + divmod(res["seconds"], 60)), flush=True)
        print("  " + report(run_dir))
        print("  " + (pdf(run_dir) or "no Chromium or Chrome: no report.pdf"))
        prompt(run_dir)
    if len(runs) > 1:                       # the machines side by side
        rows = [[label] + [next((c["status"] for c in s["checks"] if c["name"] == n), "" if s["boots"] else "no boot") for n in wanted]
                for label, _, s in runs]
        page = "<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>pfs3-checker: machines</title><style>%s</style></head><body>" \
               "<h1>PFS3 handler test: machines</h1><p>%s, handler <b>%s</b>, %s. Each machine's report is in its directory.</p>%s</body></html>" % (
                   CSS, esc(runs[0][2]["package"]), esc(a.handler), esc(stamp), table(["Machine"] + wanted, rows))
        open(os.path.join(top, "machines.html"), "w").write(page)
        print("\n" + os.path.join(top, "machines.html"))
    last = [r for r in runs if r[2]["boots"]]
    if last:
        print("\n" + "=" * 78 + "\nPrompt for the review (one a machine: %s):\n" % ", ".join(os.path.join(r[1], "PROMPT.md") for r in last)
              + "=" * 78 + "\n" + open(os.path.join(last[-1][1], "PROMPT.md")).read())
    return 1 if any(c["status"] == "fail" for _, _, s in runs for c in s["checks"]) or len(last) < len(runs) else 0


if __name__ == "__main__":
    sys.exit(main())
