# SPDX-License-Identifier: MIT
"""Check a stationary Linux source release. Never import the inspected modules."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys


SCRIPT = Path(__file__).absolute()
ROOT = SCRIPT.parent.parent
COUNTS = dict(entry=8, consumer=8, producer=11, inspect=41, localstore=13, workflow=8)
RUNTIME_SHA256 = "49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134"
HEX = re.compile("[0-9a-f]{64}")
# Helpers are distributed alongside the manifest, outside its 89 sources.
HELPERS = {
    "stream/example.py": "fdd0205a8642abb4921f3fb51e1ebb5ed1aecfa473405618bc34eb4a2a33cc69",
    "stream/check_result.py": "a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1",
    "stream/reference.py": "9486852504b8cbb077bf87d5458110d21b1bbb0399cc65eb1bffa07f2f424399",
}
# Optional checkout files are outside the runtime digest. Check them when present.
EXTRAS = {
    "inspect/.gitattributes": "8ab9e3d6cb715f953b0e858ffa5f23c91a45fe0164f0ee30842d076186aa8f50",
    "inspect/example.sh": "f815baa33e113c11e4e3d7dd67c1eb88a623643a8db40c24e54ef9b85d53512a",
    "inspect/FORMAT.md": "dba0506384f932800650da7fb114e0921a57c0678f014c93f8a44e626143a296",
    "inspect/README.md": "11c5c0c003d7963b4dc86547468a4700ca9ccabbdc1c08b0aefc8772cc6ae0d3",
    "inspect/viewer.html": "c5c5be690aaed68cd508bbe1e36a6ff5a2cfc52d26b23f834e6ee3e273a9d1e6",
    "inspect/example/confirm.mjs": "9dd7c276720bec00eb15611735127a9c1a285e93d0318800d5d5853b238aef04",
    "inspect/example/expect.mjs": "4454807b4797f1d368ba78f2a8ec622a04ed968c7a7635a237b64bcd06ca8f7b",
    "inspect/example/phantom.mjs": "88dd6c92699b06463ac440be0935fede5420ddf2102350d86993c70de35f3730",
    "inspect/example/plane.mjs": "9ffe0f7d3a380c5fdfad17657015aa080950e49a7a98c465f7fb1e55998c1b91",
    "workflow/README.md": "a5e6a7be95b13627a441983da84b04d37aeb1e153a3c5c0a084b8bc08828ebff",
}
for folder in ("entry", "producer", "consumer", "workflow", "localstore", "stream"):
    EXTRAS[folder + "/.gitattributes"] = sha256(b"* -text\n").hexdigest()


class Refused(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def state(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def read(path, before):
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and 0 < before.st_size <= 1 << 20, "expected a small single-link file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        require(state(os.fstat(fd)) == state(before), "identity changed")
        data = f.read(before.st_size + 1)
        require(len(data) == before.st_size and state(os.fstat(fd)) == state(before),
                "file changed")
    return data


def inventory(raw, expected):
    require(expected == RUNTIME_SHA256 == sha256(raw).hexdigest(),
            "trusted manifest digest mismatch")
    pins = json.loads(raw)
    require(type(pins) is dict and len(pins) == sum(COUNTS.values())
            and raw == (json.dumps(pins, sort_keys=True, separators=(",", ":")) + "\n").encode(),
            "expected the canonical 89-file inventory")
    sizes = dict.fromkeys(COUNTS, 0)
    for name, pin in pins.items():
        parts = name.split("/")
        require(2 <= len(parts) <= 5 and len(name) <= 128 and parts[0] in sizes
                and all(re.fullmatch(r"[\w][\w.-]*", p, re.ASCII) for p in parts)
                and "__pycache__" not in parts and name not in EXTRAS
                and (parts[-1] == "LICENSE" or name.endswith(
                    (".py", ".cpp", ".hpp", ".mjs", ".patch", ".md", ".json")))
                and type(pin) is str and HEX.fullmatch(pin), "invalid inventory member")
        sizes[parts[0]] += 1
    require(sizes == COUNTS, "wrong runtime layout")
    return pins


def crosscheck(pins, docs):
    workflow, native = "workflow/sources.json", "inspect/native/sources.json"
    public = {k: v for k, v in pins.items()
              if k.split("/")[0] in ("workflow", "inspect", "localstore")
              and k not in (workflow, "workflow/flow.py")}
    require(len(public) == 60 and public == docs[workflow], "workflow inventory mismatch")
    require(len(docs[native]) == 31 and all(pins["inspect/" + k] == v
            for k, v in docs[native].items()), "native inventory mismatch")


phase = "startup"


def verify():
    global phase
    require(sys.platform == "linux" and sys.byteorder == "little"
            and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 12) and sys.flags.isolated
            and sys.flags.no_site and sys.flags.dont_write_bytecode and not sys.flags.optimize,
            "use Linux CPython 3.12 with -I -B -S")
    require(len(sys.argv) == 2, "supply the trusted SOURCES.json SHA-256")
    require(ROOT.anchor == "/" and ROOT != Path("/") and SCRIPT == ROOT / "stream/verify_release.py"
            and Path(sys.argv[0]).absolute() == SCRIPT and SCRIPT.resolve(strict=True) == SCRIPT
            and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", str(ROOT))
            and not any(p.lower().endswith(".partial") for p in ROOT.parts),
            "use an absolute physical checkout path")
    versions, seen = {}, set()

    def watch(rel, directory=False):
        global phase
        phase = rel or "checkout"
        path = ROOT / rel
        s = path.lstat()
        key = s.st_dev, s.st_ino
        require(s.st_ino and key not in seen and not stat.S_ISLNK(s.st_mode)
                and path.resolve(strict=True) == path, "aliased path")
        seen.add(key)
        versions[path] = state(s)
        if directory:
            require(stat.S_ISDIR(s.st_mode), "expected a directory")
        else:
            return read(path, s)

    watch("", True)
    watch("stream", True)
    watch("stream/verify_release.py")
    if os.path.lexists(ROOT / "stream/.gitattributes"):
        require(watch("stream/.gitattributes") == b"* -text\n", "unexpected attributes")
    pins = inventory(watch("stream/SOURCES.json"), sys.argv[1])
    for name, expected in HELPERS.items():
        helper = watch(name)
        require(sha256(helper).hexdigest() == expected, "helper digest mismatch")
        compile(helper, name, "exec", dont_inherit=True)
    allowed = {**pins, **EXTRAS}
    directories = {d.as_posix() for k in allowed for d in Path(k).parents}
    checked, python_files, docs = set(), set(), {}

    def scan(folder):
        global phase
        watch(folder, True)
        with os.scandir(ROOT / folder) as entries:
            for item in entries:
                phase = folder
                name = folder + "/" + item.name
                if name in directories:
                    scan(name)
                    continue
                require(name in allowed, "unexpected directory entry")
                raw = watch(name)
                require(sha256(raw).hexdigest() == allowed[name], "file digest mismatch")
                if name in pins:
                    checked.add(name)
                if name.endswith(".py"):
                    compile(raw, name, "exec", dont_inherit=True)
                    python_files.add(name)
                if name.endswith("/sources.json"):
                    docs[name] = json.loads(raw)

    for folder in COUNTS:
        scan(folder)
    phase = "runtime inventory"
    missing = sorted(set(pins) - checked)
    if missing:
        raise Refused("missing " + missing[0])
    require(len(python_files) == 47, "wrong Python file count")
    crosscheck(pins, docs)
    phase = "final identity check"
    require(all(state(p.lstat()) == before for p, before in versions.items()),
            "checkout changed during verification")
    return dict(ok=True, files=len(checked), pythonFiles=len(python_files), sourcesSha256=sys.argv[1])


if __name__ == "__main__":
    try:
        print(json.dumps(verify(), separators=(",", ":")), flush=True)
    except Refused as exc:
        sys.exit(f"Source check failed during {phase} ({exc}).")
    except Exception:
        sys.exit(f"Source check failed during {phase}.")
