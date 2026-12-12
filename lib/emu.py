"""What the checks need of the host: where the Kickstart ROM, the Workbench
disk and the tools are, the floppy image tool, the Amiga helper programs,
and an environment for an emulator that draws and plays nowhere.

    roms/        Kickstart ROMs (default_rom() picks one; or PFS_ROM); the machine
                 around it is PFS_MODEL, PFS_CPU, PFS_CONTROLLER
    workbench/   the Workbench disk the boot floppies take their C commands
                 from (the first *.adf; or PFS_WB)
    tools/m68k/  m68k-floppy (needed), m68k-asm (only to rebuild amiga/bin)
    amiga/src/   the helper programs' sources, amiga/bin/ their executables
    work/        everything a run makes on the way
"""
import os, shutil, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = "work"


def first(folder, exts):
    """the first file of folder (relative to ROOT) with one of the extensions"""
    try:
        names = sorted(n for n in os.listdir(os.path.join(ROOT, folder)) if n.lower().endswith(exts))
    except OSError:
        names = []
    return os.path.join(folder, names[0] if names else "MISSING" + exts[0])


def default_rom():
    """the ROM for the default machine, an A1200: the last by name of those
    with "1200" in their name, else the first of roms/"""
    try:
        fit = sorted(n for n in os.listdir(os.path.join(ROOT, "roms")) if n.lower().endswith((".rom", ".bin")) and "1200" in n)
    except OSError:
        fit = []
    return os.path.join("roms", fit[-1]) if fit else first("roms", (".rom", ".bin"))


ROM = os.environ.get("PFS_ROM") or default_rom()
WB = os.environ.get("PFS_WB") or first("workbench", (".adf",))
# the machine: an Amiberry model (A1200, A600, A4000, A500, ...), another CPU
# than the model's (68000 ... 68060) and where the hard disk hangs
MODEL = os.environ.get("PFS_MODEL") or "A1200"
CPU = os.environ.get("PFS_CPU") or ""
CONTROLLER = os.environ.get("PFS_CONTROLLER") or ("ide0" if MODEL.upper() in ("A600", "A1200", "A4000") else "uae0")
FLOPPY = os.path.join("tools", "m68k", "m68k-floppy")
ASM = os.path.join("tools", "m68k", "m68k-asm")


# PFS_FAST: for checks of what ends up on the disk, not of timing: the CPU
# as fast as the host allows (a boot that reads a whole volume: 1 minute, not 8).
FAST = ["-s", "cpu_speed=max", "-s", "cycle_exact=false", "-s", "cpu_cycle_exact=false", "-s", "floppy_speed=800"]


def amiberry(adf, rom, hdf):
    """the emulator's command line: the machine, adf in DF0:, hdf (an RDB
    image) as its first hard disk"""
    return (["amiberry", "-s", "gfx_api_options=software", "--model", MODEL, "-0", adf, "-G", "-w", "0", "-r", rom]
            + (["-s", "cpu_model=" + CPU] if CPU else [])
            + (FAST if os.environ.get("PFS_FAST") else [])
            + [x for o in os.environ.get("PFS_EMU", "").split() for x in ("-s", o)]     # more settings: "key=value ..."
            + ["-s", "hardfile2=rw,DH0:%s,0,0,0,512,0,,%s" % (hdf, CONTROLLER)])


def floppy(*args):
    return subprocess.run([FLOPPY] + list(args), check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout


def build(name):
    """amiga/src/NAME.s -> amiga/bin/NAME: assembled anew where the
    assembler is installed, else the executable that came with the kit"""
    out = os.path.join("amiga", "bin", name)
    if os.path.exists(ASM):
        p = subprocess.run([ASM, "-I", "amiga/src", "-f", "hunk-exe", "amiga/src/%s.s" % name, "-o", out, "--Werror"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode:
            raise RuntimeError("amiga/src/%s.s does not assemble:\n%s" % (name, p.stdout))
    elif not os.path.exists(out):
        raise FileNotFoundError("%s: no executable and no assembler (%s)" % (out, ASM))
    return out


def env():
    e = dict(os.environ, SDL_VIDEODRIVER="offscreen", SDL_RENDER_DRIVER="software",
             SDL_AUDIODRIVER="dummy",
             SDL_AUDIO_DRIVER="dummy", PULSE_SERVER="none", GALLIUM_DRIVER="llvmpipe")
    # (BENCH_TAG: a second run beside another, its own socket and files)
    xdg = os.path.join(ROOT, WORK, "xdg", "bench" + os.environ.get("BENCH_TAG", ""))
    shutil.rmtree(xdg, True)
    os.makedirs(xdg, mode=0o700)
    e["XDG_RUNTIME_DIR"] = xdg
    return e
