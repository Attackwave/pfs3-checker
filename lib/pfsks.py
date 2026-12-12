#!/usr/bin/env python3
"""A PFS3 hard disk used by the handler in its RDB, under Kickstart.

    python3 lib/pfsks.py IMAGE.hdf [ROM]
    python3 lib/pfsks.py IMAGE.hdf --script STARTUP [ROM]   (its log only)
    python3 lib/pfsks.py IMAGE.hdf --doctor PFSDOCTOR [ROM]

Kickstart (ROM, the A1200 3.2.3 image by default) boots a floppy whose
start-up sequence lists the partition PDH0: (Dir ALL), reads every file
on it (List ALL FILES with Type into NIL:), writes a file and deletes
another of its own -- with the PFS3 handler in the disk's RDB. The log
comes back from the floppy; lib/pfscheck.py checks the image after.
A failed command shows in the log (each one's return code is echoed).
With --doctor the handler's own checker (the file PFSDOCTOR, put on the
floppy) runs CHECK on the partition before the handler has written and
after: every line it prints but its banner and "found no errors" counts as
a finding (its return code is 0 either way).

Needs a Workbench disk in workbench/ (Dir, List, Type, Copy, Delete).
"""
import os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, "lib")
import emu as rb
import pfscheck

OUT = os.path.join("work", "pfsks" + os.environ.get("BENCH_TAG", ""))
ROM = rb.ROM
SCRIPT = """failat 21
dir PDH0: all >df0:log
echo "dir rc $RC" >>df0:log
list PDH0: all files lformat "type *"%%p%%n*" >NIL:" >ram:types
execute ram:types
echo "type rc $RC" >>df0:log
copy df0:c/dir PDH0:kswritten
echo "copy rc $RC" >>df0:log
copy df0:c/dir PDH0:ksgone
delete PDH0:ksgone
echo "delete rc $RC" >>df0:log
dir PDH0: >>df0:log
wait 10
echo "done" >df0:result
"""


DOCTOR = "pfsdoctor PDH0: CHECK NONINTERACTIVE >>df0:log\n"


def boot_disk(script=None, doctor=None, extra=()):
    """extra: more Workbench C commands by name, and (local file, name in c/)"""
    os.makedirs(OUT, exist_ok=True)
    adf = os.path.join(OUT, "ks_boot.adf")
    if os.path.exists(adf):
        os.remove(adf)
    rb.floppy(adf, "--format", "PfsKs", "--ffs", "--make-dir", "c", "--make-dir", "s")
    for cmd in ("Dir", "List", "Type", "Copy", "Delete", "Execute", "Echo", "FailAt",
                "MakeLink", "MakeDir", "Filenote", "Wait") + tuple(e for e in extra if isinstance(e, str)):
        local = os.path.join(OUT, cmd)
        try:
            open(local, "wb").write(rb.floppy(rb.WB, "--extract", "C/" + cmd))
        except subprocess.CalledProcessError:
            continue                    # a shell built-in on this Workbench
        rb.floppy(adf, "--add-file", local, "c/" + cmd)
    for local, name in (e for e in extra if not isinstance(e, str)):
        rb.floppy(adf, "--add-file", local, "c/" + name)
    if doctor:
        rb.floppy(adf, "--add-file", doctor, "c/pfsdoctor")
        asl = os.path.join(OUT, "asl.library")      # (the checker opens it)
        open(asl, "wb").write(rb.floppy(rb.WB, "--extract", "Libs/asl.library"))
        icon = rb.build("iconstub")                 # (which opens this one; the ROM's asks the disk)
        rb.floppy(adf, "--make-dir", "libs")
        rb.floppy(adf, "--add-file", asl, "libs/asl.library")
        rb.floppy(adf, "--add-file", icon, "libs/icon.library")
        script = script or ("echo \"doctor before\" >df0:log\n" + DOCTOR
                            + SCRIPT.replace("%%", "%").replace(">df0:log", ">>df0:log", 1)
                            .replace("wait 10", "echo \"doctor after\" >>df0:log\n" + DOCTOR + "wait 10"))
    ss = os.path.join(OUT, "startup-sequence")
    open(ss, "w").write(script or SCRIPT.replace("%%", "%"))
    rb.floppy(adf, "--add-file", ss, "s/startup-sequence")
    boot = bytearray(rb.floppy(rb.WB, "--bootblock"))
    boot[3] = 1
    img = bytearray(open(adf, "rb").read())
    img[:1024] = boot
    open(adf, "wb").write(img)
    rb.floppy(adf, "--fix-bootblock")
    return adf


def run(hdf, adf, rom=ROM, cancel=False, more=()):
    """Kickstart on adf with hdf as its IDE disk, until the start-up
    sequence wrote "done". cancel: Left Amiga + B every 20 seconds, the
    negative gadget of a requester a damaged volume brings up. more:
    further emulator arguments (other disks).

    It is given up as hung when no disk of the machine was written to for
    PFSKS_STALL seconds (300 on the fast machine, else 900): a machine that works writes its log, one
    that loops or waits writes nothing. PFSKS_WAIT (600 s) is the limit for
    a run that keeps writing. An emulator that grows past PFSKS_RSS MB
    (4096) is given up too: on some damaged volumes it was seen to take 20 GB
    of the host's memory within four minutes."""
    log = open(os.path.join(OUT, "kick.log"), "w")
    env = rb.env()
    emu = subprocess.Popen(rb.amiberry(adf, rom, hdf) + list(more),
                           env=env, stdout=log, stderr=log)
    ok = False
    disks = [adf, hdf] + [m for a in more for m in re.findall(r"hardfile2=[^:]*:([^,]+),", a)]
    # (a slow machine reading a whole volume writes nothing for minutes)
    stall = int(os.environ.get("PFSKS_STALL") or (300 if os.environ.get("PFS_FAST") else 900))
    seen, moved, mb = None, time.time(), 0
    grown = int(os.environ.get("PFSKS_RSS", "4096"))
    def last_line():
        try:
            return ([l for l in rb.floppy(adf, "--extract", "log").decode("latin-1", "replace").splitlines() if l.strip(". ")] or ["(no log)"])[-1][:100]
        except subprocess.CalledProcessError:
            return "(no log)"
    try:
        deadline = time.time() + int(os.environ.get("PFSKS_WAIT", "600"))
        while time.time() < deadline:
            time.sleep(5)
            try:                            # (no /proc: no such watch)
                mb = int(open("/proc/%d/statm" % emu.pid).read().split()[1]) * os.sysconf("SC_PAGE_SIZE") >> 20
            except (OSError, ValueError, IndexError):
                mb = 0
            if mb > grown:
                print("pfsks: the emulator grew to %d MB, given up; the log's last line: %s" % (mb, last_line()), flush=True)
                break
            now = [os.path.getmtime(d) for d in disks if os.path.exists(d)]
            if now != seen:
                seen, moved = now, time.time()
            elif time.time() - moved > stall:
                print("pfsks: no disk written to for %d s, given up; the log's last line: %s" % (stall, last_line()), flush=True)
                break
            try:
                if b"done" in rb.floppy(adf, "--extract", "result"):
                    ok = True
                    break
            except subprocess.CalledProcessError:
                pass
            if cancel and int(time.time()) % 20 < 5:
                import socket
                # (then Return: without a requester the B is typed into the
                # console, and a console with a typed character holds its
                # output back -- every command with a message stood still)
                for line in ("SEND_KEY\t102\t1", "SEND_KEY\t53\t1", "SEND_KEY\t53\t0", "SEND_KEY\t102\t0",
                             "SEND_KEY\t68\t1", "SEND_KEY\t68\t0"):
                    try:
                        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        c.connect(os.path.join(env["XDG_RUNTIME_DIR"], "amiberry.sock"))
                        c.sendall((line + "\n").encode())
                        time.sleep(0.3)
                        c.close()
                    except OSError:
                        break
        if not ok:                          # what stands on the screen: OUT/hung.png
            import socket
            try:
                c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                c.connect(os.path.join(env["XDG_RUNTIME_DIR"], "amiberry.sock"))
                c.sendall(("SCREENSHOT\t%s\n" % os.path.abspath(os.path.join(OUT, "hung.png"))).encode())
                time.sleep(2)
                c.close()
            except OSError:
                pass
    finally:
        # quit, not killed: the emulator hands a hard file's last writes to
        # the host file only as it ends
        emu.terminate()
        try:
            emu.wait(10 if mb > grown else 60)     # (one that grows is not waited for)
        except subprocess.TimeoutExpired:
            emu.kill()
    if not ok and not cancel:
        sys.exit("no result")
    return ok


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    args = sys.argv[1:]
    script = None
    if "--script" in args:                  # another start-up sequence: its log, no checks
        i = args.index("--script")
        script = open(args[i + 1]).read()
        del args[i:i + 2]
    doctor = None
    if "--doctor" in args:
        i = args.index("--doctor")
        doctor = args[i + 1]
        del args[i:i + 2]
    hdf = os.path.abspath(args[0])
    rom = args[1] if len(args) > 1 else ROM
    adf = boot_disk(script, doctor)
    run(hdf, adf, rom)
    out = rb.floppy(adf, "--extract", "log").decode("latin-1", "replace")
    print(out)
    if script:
        return 0
    d = pfscheck.load(hdf)
    off = pfscheck.rdb_offset(d)
    errs = pfscheck.Check(memoryview(d)[off:] if off else d).run()
    for e in errs:
        print("ERROR " + e)
    bad = errs or any(("rc %s" % n) in out for n in range(5, 30))
    print("pfsks: %s" % ("failed" if bad else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
