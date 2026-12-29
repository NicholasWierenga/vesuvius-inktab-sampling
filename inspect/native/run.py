# SPDX-License-Identifier: MIT
"""Build locally, then make one private ITD1. Input contract in README.md."""
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C", OMP_NUM_THREADS="4",
           OMP_THREAD_LIMIT="4", OMP_DYNAMIC="FALSE")
phase = "arguments"
usage = ("build NEW_BIN | (fast|direct) NODE BIN CORE MESH CUBES_TXT "
         "Z Y X LEFT TOP WIDTH HEIGHT NEW_RESULT")


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def local(text):
    p = Path(text)
    need(p.is_absolute() and str(p) == text and text == str(p.resolve()) and
         p != Path("/") and not re.search(r'[\x00-\x1f,?*\\\[\]{}]', text),
         "use canonical absolute paths without links or permission wildcards")
    return p


def digest(p):
    need(p.is_file() and p.resolve() == p and p.stat().st_nlink == 1,
         "expected a stable, single-link regular file")
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def snapshot(core, mesh, listing):
    # Trusted stationary tree. Detect routine replacements across child processes.
    def identity(p):
        s = p.lstat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, "expected regular input")
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    names = {"meta.json", "x.tif", "y.tif", "z.tif"}
    for p in mesh.iterdir():
        need(p.name in names, "unexpected mesh member")
    state = [identity(core), *(identity(mesh / n) for n in sorted(names)), identity(listing)]
    need(0 < state[-1][2] <= 137*6144, "inventory size")
    rows = listing.read_bytes().splitlines()
    need(len(rows) <= 6144, "too many cube declarations")
    for row in rows:
        if not row:
            continue
        name = row.rsplit(b" ", 1)[-1]
        if name != b"-":
            need(re.fullmatch(rb"[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}", name), "cube basename")
            state.append(identity(listing.parent / name.decode("ascii")))
    return state


def write(p, value):
    data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with p.open("xb") as f:
        need(f.write(data) == len(data), "short write")
    need(p.read_bytes() == data, "record readback failed")
    return hashlib.sha256(data).hexdigest()


def sources():
    pins = ROOT / "sources.json"
    for rel, expected in json.loads(pins.read_bytes()).items():
        p = ROOT.parent / rel
        need(p.is_relative_to(ROOT.parent) and ".." not in p.parts and
             p.is_file() and digest(p) == expected, "missing or changed source " + rel)
    return digest(pins)


def compile_tools(folder, pin):
    folder.mkdir(mode=0o700)
    targets = {}
    for name in ("fast", "direct", "equal"):
        flags = ["-std=c++20", "-O3", "-march=native", "-fno-fast-math", "-ffp-contract=off"]
        if name == "equal":
            args = [*flags, ROOT / "equal/equal.cpp", "-l:libz.so.1"]
        else:
            args = [*flags, "-fopenmp"]
            if name == "direct":
                args.append("-DSTRIDEFAST_DIRECT=1")
            args.append(ROOT / "stridefast/stridefast.cpp")
        exe = folder / name
        subprocess.run(["/usr/bin/g++", *args, "-o", exe], check=True, cwd=folder,
                       env=dict(ENV, TMPDIR=str(folder)), stdin=subprocess.DEVNULL)
        targets[name] = digest(exe)
    need(sources() == pin, "sources changed during build")
    write(folder / "build.json", dict(sources=pin, binaries=targets))
    return dict(built=True, sources=pin)


def call(label, *args):
    global phase
    phase = label
    r = subprocess.run([str(a) for a in args], env=ENV, stdin=subprocess.DEVNULL,
                       capture_output=True)
    if r.returncode or r.stderr:
        # Suppress private paths and block coordinates from child diagnostics.
        if r.returncode == 2 and not r.stdout and (b"unknown required block" in r.stderr or
                                                    b"undeclared required block" in r.stderr):
            raise ValueError("missing required block, check the desktop plan and verified inventory")
        raise ValueError(f"tool refused or emitted diagnostics (exit {r.returncode})")
    data = json.loads(r.stdout)
    need(type(data) is dict, "missing receipt")
    return data


def expect(record, **fields):
    for key, val in fields.items():
        got = record.get(key)
        need(type(got) is type(val) and got == val, "mismatched " + key)


def run(mode, args, pin):
    node, folder, core, mesh, listing = map(local, args[:5])
    raw = args[5:12]
    need(all(re.fullmatch(r"0|[1-9][0-9]{0,7}", a) for a in raw), "unsigned decimal arguments")
    shape = list(map(int, raw[:3]))
    x, y, w, h = map(int, raw[3:])
    need(all(1 <= n <= 262144 for n in shape) and 1 <= w <= 1536 and 1 <= h <= 1536,
         "invalid voxel shape or target size")
    dest = local(args[-1])
    need(listing.parent != Path("/") and
         all(not dest.is_relative_to(p) for p in (ROOT.parent, folder, mesh, listing.parent)),
         "use separate software, cube and output directories")
    build = json.loads((folder / "build.json").read_bytes())
    expect(build, sources=pin)
    for tool in (mode, "equal"):
        expect(build["binaries"], **{tool: digest(folder / tool)})
    before = snapshot(core, mesh, listing)
    dest.mkdir(mode=0o700)
    target = dict(x=x, y=y, width=w, height=h)
    base = [node, "--max-old-space-size=2048", "--permission", "--no-addons",
            f"--allow-fs-read={core}", f"--allow-fs-read={mesh}"]
    check = call("checking grid, sheet or cubes", *base,
                 f"--allow-fs-read={ROOT.parent}", f"--allow-fs-read={listing.parent}",
                 ROOT / "guard.mjs", core, mesh, listing, *raw)
    expect(check, shape=shape)
    req = check["request"]
    expect(req, kind="mesh", step=20, sign=1, **target)
    request = dest / "mesh-request.json"
    signature = write(request, req)
    js = ROOT / "streamfast"
    grid = dest / "grid.sk20"
    pack = call("packing the full sheet", *base, f"--allow-fs-read={js}",
                f"--allow-fs-read={dest}", f"--allow-fs-write={dest}",
                js / "make.mjs", "pack", core, request, signature, mesh, grid)
    n = grid.stat().st_size
    expect(pack, mode="pack", format="SK20", fullSource=True, step=20, sign=1,
           requestSha256=signature, sourceBytes=check["sourceBytes"], bytes=n,
           xyzBytes=12*req["w"]*req["h"], sha256=check["gridSha256"], **target)
    need(digest(grid) == pack["sha256"], "packed geometry disagrees with regional read")
    need(digest(listing) == check["listSha256"], "changed cube inventory")
    deck = dest / "deck.itd"
    result = call("sampling or writing the deck", folder / mode, "render",
                  *shape, grid, listing, deck, 4)
    size = 32 + 18*w*h
    common = dict(format="ITD1", verified=True, sites=w*h, sign=1, shift=0, **target)
    expect(result, complete=True, mode="fused", threads=4, depth=17, step=20,
           backend="avx2" if mode == "fast" else "direct", knotBytes=n, outputBytes=size,
           blocks=check["blocks"], stored=check["stored"], blockBytes=check["stored"]*64**3,
           zeroBlocks=check["blocks"]-check["stored"], **common)
    count = result["supported"]
    need(type(count) is type(result["active"]) is int and 0 <= count <= result["active"] <= w*h,
         "invalid support counts")
    final = call("independent reopen", folder / "equal", deck, "--expect",
                 w, h, x, y, 1, 0, "--supported", count)
    expect(final, registration_compared=True, supported=count, bytes=size,
           unsupported=w*h-count, raw_bytes=17*w*h, **common)
    need(digest(request) == signature and digest(listing) == check["listSha256"] and
         digest(grid) == pack["sha256"] and deck.stat().st_size == size, "changed inputs or output")
    need(snapshot(core, mesh, listing) == before, "changed input identity")
    summary = dict(complete=True, backend=result["backend"], bytes=size,
                   supported=count, sha256=digest(deck))
    write(dest / "COMPLETE.json", dict(product=summary, shape=shape, inputs=check, pack=pack,
           render=result, readback=final, build=build))
    return summary


def main(args):
    global phase
    need(sys.platform == "linux" and sys.byteorder == "little", "Linux little-endian required")
    need((len(args) == 2 and args[0] == "build") or
         (len(args) == 14 and args[0] in ("fast", "direct")), usage)
    local(str(ROOT.parent))
    phase = "source check"
    pin = sources()
    if args[0] == "build":
        phase = "local build"
        folder = local(args[1])
        need(not folder.is_relative_to(ROOT.parent), "place build outside inspect")
        return compile_tools(folder, pin)
    phase = "input or build check"
    return run(args[0], args[1:], pin)


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), separators=(",", ":")), flush=True)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        why = str(exc) if type(exc) is ValueError else type(exc).__name__
        sys.exit(f"Native inspection stopped during {phase}: {why}")
