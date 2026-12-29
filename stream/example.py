# SPDX-License-Identifier: MIT
"""Make generated inputs and an ordinary, unbound direct job. No renderer."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import stat
import sys


ROOT = Path(__file__).absolute().parent.parent
MANIFEST = "a40773b444df8a9d016f8c424e4a982d695a725f9b653eb601bf2d435a6d47b6"


def checked(name, digest):
    path = ROOT / name
    info = path.lstat()
    if not (path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1 and 0 < info.st_size <= 1 << 20):
        raise ValueError("expected an ordinary release file")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("changed release file")
    return raw


def generate(new_root, build_sha256):
    # Only these four checkout files are imported. Nothing is loaded from the job.
    pins = json.loads(checked("workflow/sources.json", MANIFEST))

    def load(name):
        checked(name, pins[name])
        path = ROOT / name
        spec = spec_from_file_location("fixture_" + path.stem, path)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    contract = load("workflow/contract.py")
    folder = contract.path(new_root, new=True)
    contract.require(not folder.is_relative_to(ROOT) and contract.pin(build_sha256))
    phantom = load("workflow/phantom.py")
    plane = load("inspect/native/example.py")
    store = load("localstore/generated.py")
    folder.mkdir(mode=0o700)
    fields = phantom.create(folder, plane, store)
    # The published generator computes its own answers. Never persist them.
    del fields["expected"]
    job = dict(format="local-inspect-v1", mode="direct", sign=1, shift=0,
               meshPath=str(folder / "mesh"), groupPath=str(folder / "volume"),
               buildSha256=build_sha256, packetSha256=None, **fields)
    mesh, volume = contract.registration(job)
    contract.require(job["shape"] == [64, 128, 128] and job["step"] == 20
                     and job["target"] == dict(x=11, y=13, width=73, height=53)
                     and job["group"]["codec"] == "raw"
                     and json.loads(contract.read(mesh / "meta.json", 65536))["scale"] == [0.05, 0.05]
                     and contract.stamp(volume / "0/c/0/0/0")[2] == 3 * 64**3 + 65540)
    data = contract.encode(job)
    contract.require(len(data) <= 65536)
    job_sha = contract.write_new(folder / "job.json", data)
    return contract.encode(dict(created=True, jobSha256=job_sha))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Use python3.12 -I -B -S stream/example.py NEW_ROOT BUILD_SHA256")
    try:
        if not (sys.platform == "linux" and sys.byteorder == "little"
                and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
                and sys.flags.isolated and sys.flags.no_site
                and sys.flags.dont_write_bytecode and not sys.flags.optimize):
            raise ValueError("unsupported interpreter")
        os.umask(0o077)
        sys.stdout.buffer.write(generate(*sys.argv[1:]))
        sys.stdout.buffer.flush()
    except Exception:
        sys.exit("Example refused. Check the checkout, fresh absolute path and build digest.")
