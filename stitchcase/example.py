# SPDX-License-Identifier: MIT
"""Stage or check a small synthetic direct-stream stitching example.

Stage stitchcase/ beside directtiler/. Supply the authenticated IBP1-build-v2
build.json digest. Job paths describe a read-only mount of NEW_DIR/input.
The expected/ directory holds analytical references only. This tool creates
no application receipts and launches no application.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from types import ModuleType, SimpleNamespace


REVISION = "49f2022ce20635f728409925c51a5271702af093"
MOUNT = "/input/stitch"
NAMES = ("nw", "ne", "sw", "se")
XYWH = ("x", "y", "width", "height")
RUNTIME = dict(
    mode="direct", step=20, sign=1, shift=0, depth=17, overlap=2,
    coreSha256="b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    entrySha256="ebc0936cc81056e3699d93d8873d0e83f0a4330c8db343f81913df813cedd0b7",
    sourcesSha256="49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134",
    checkerSha256="a0ffd4d14e0ddfc72b19865e9e3b2d8bff3d6dc8a719a39a40e39176d110fef1",
)


def _need(condition, reason):
    if not condition:
        raise ValueError(reason)


def _pin(value):
    _need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value),
          "supply a lowercase SHA-256 digest")
    return value


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _digest(data):
    return sha256(data).hexdigest()


def _mount(text):
    _need(type(text) is str and 0 < len(text.encode("utf-8")) <= 4096,
          "invalid Linux input root")
    path = PurePosixPath(text)
    _need(path.anchor == "/" and path.name and ".." not in path.parts
          and str(path) == text and not re.search(r"[\x00-\x1f,?*\\\[\]{}]", text)
          and not any(part.lower().endswith(".partial") for part in path.parts),
          "expected a direct absolute Linux input root")
    return path


def _stamp(st, directory=False):
    valid = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    _need(valid and not getattr(st, "st_file_attributes", 0) & 0x441400,
          "use ordinary local files and directories")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _root(value, *, new):
    path = Path(value)
    _need(path.is_absolute() and path.name and ".." not in path.parts and
          not path.as_posix().startswith("//"), "use an absolute private path")
    if os.name == "nt":
        _need(all(":" not in p and not p.endswith((" ", ".")) and not Path(p).is_reserved()
                  for p in path.parts[1:]), "invalid Windows path")
    for ancestor in reversed(path.parents):
        _stamp(ancestor.lstat(), True)
    if new:
        if os.path.lexists(path):
            raise FileExistsError("destination already exists")
    else:
        _stamp(path.lstat(), True)
    _need(path.resolve(strict=not new) == path, "indirect destination")
    return path


def _read(path):
    ident = _stamp(path.lstat())
    _need(0 < ident[2] <= 65536, "unexpected document size")
    with path.open("rb") as handle:
        _need(_stamp(os.fstat(handle.fileno())) == ident, "file changed on open")
        raw = handle.read(65537)
        _need(_stamp(os.fstat(handle.fileno())) == ident, "file changed during read")
    _need(len(raw) == ident[2] and _stamp(path.lstat()) == ident, "incomplete document")
    return raw


def _write(path, raw):
    _need(0 < len(raw) <= 65536, "document too large")
    with path.open("xb") as handle:
        if handle.write(raw) != len(raw):
            raise OSError("short write")
    _need(_read(path) == raw, "document readback failed")
    return _digest(raw)


def _tools():
    """Load the trusted example and planner sources without site packages."""
    here = Path(__file__).resolve(strict=True).parent
    planner = here.parent / "directtiler"
    files = {k: here / f"{k}.py" for k in ("mesh", "volume", "decks", "prove")}
    files["tiler"] = planner / "tiler.py"
    files["checker"] = planner / "check_plan.py"
    modules = SimpleNamespace()
    for key, path in files.items():
        _need(path.resolve(strict=True) == path, "redirected source")
        mod = ModuleType("_stitchcase_" + key)
        mod.__file__ = str(path)
        exec(compile(_read(path), mod.__file__, "exec", dont_inherit=True), vars(mod))
        setattr(modules, key, mod)
    return modules


def _request(chart, mesh, ct, build, mount):
    _need(mesh["step"] == 20 and mesh["sign"] == 1 and mesh["shift"] == 0,
          "unexpected chart coordinates")
    _need(tuple(ct["shape"]) == chart.SHAPE == (192, 256, 128)
          and ct["group"]["name"] == "ct" and ct["group"]["codec"] == "raw"
          and _digest(_encode(ct["files"])) == ct["ctSha256"], "unexpected volume")
    job = dict(format="local-inspect-v1", mode="direct", step=20, sign=1, shift=0,
               meshPath=str(mount / "mesh"), meshSha256=mesh["meshSha256"],
               groupPath=str(mount / "ct"), group=ct["group"], shape=ct["shape"],
               target=dict(zip(XYWH, chart.TARGET, strict=True)),
               buildSha256=build, packetSha256=None)
    return _encode(dict(format="inktab-tiler-v1", parent=chart.PARENT_KNOTS,
                        ctSha256=ct["ctSha256"], job=job, packetSha256=[None] * 4))


def _members(path, names):
    _stamp(path.lstat(), True)
    _need({p.name for p in path.iterdir()} == set(names), "unexpected case inventory")


def _check_jobs(tools, folder, request):
    filenames = [name + ".json" for name in NAMES]
    _members(folder, [*filenames, "plan.json"])
    jobs = {name: _read(folder / name) for name in filenames}
    data = _read(folder / "plan.json")
    pin = _digest(data)
    _need(tools.checker.verify(request, _digest(request), data, pin, jobs) is True,
          "invalid direct plan")
    plan = json.loads(data)
    _need(_encode(plan["runtime"]) == _encode(RUNTIME)
          and plan["parent"] == tools.mesh.PARENT, "wrong direct release or parent grid")
    for tile, box in zip(plan["tiles"], tools.mesh.ROIS, strict=True):
        _need(tile["target"] == dict(zip(XYWH, box, strict=True)), "misregistered tile")
    return pin, {name: _digest(jobs[name + ".json"]) for name in NAMES}


def _check_decks(tools, directory, references):
    files = [directory / (name + ".itd") for name in NAMES]
    proof = tools.prove.check(files)
    _need(proof["matched"] is True and proof["sites"] == 15729
          and proof["supported"] == 13701 and proof["samples"] == 17 * 15729
          and proof["holes"] == 1600 and proof["validZero"] == 428,
          "unexpected synthetic support")
    _need(references["format"] == "synthetic-itd1-reference-v1", "reference type")
    hashes = {}
    for name, rect, written, checked in zip(NAMES, tools.mesh.ROIS, references["tiles"],
                                            proof["tiles"], strict=True):
        _need(written["name"] == checked["name"] == name and written["file"] == name + ".itd"
              and written["target"] == dict(zip(XYWH, rect, strict=True))
              and tuple(checked["rect"]) == rect
              and all(written[k] == checked[k] for k in ("sha256", "bytes", "supported")),
              "reference disagrees with the independent proof")
        hashes[name] = _pin(checked["sha256"])
    return proof, hashes


def _assemble(root, mount, build, tools, *, create):
    """Create once or reconstruct a manifest entirely from the closed files."""
    inputs, jobs, expected = (root / part for part in ("input", "jobs", "expected"))
    case = {"input", "jobs", "expected", "request.json"}
    if create:
        root.mkdir(mode=0o700)
        inputs.mkdir(mode=0o700)
        mesh = tools.mesh.write_mesh(inputs / "mesh")
        ct = tools.volume.write_volume(inputs / "ct")
    else:
        _members(root, case | {"manifest.json"})
        _members(inputs, {"mesh", "ct"})
        mesh = tools.mesh.validate_mesh(inputs / "mesh")
        ct = tools.volume.validate_volume(inputs / "ct")

    request = _request(tools.mesh, mesh, ct, build, mount)
    path = root / "request.json"
    if create:
        pin = _write(path, request)
        result = tools.tiler.write(request, pin, jobs)
        _need(result["ok"] is True, "planner did not confirm the four jobs")
    _need(_read(path) == request, "request differs from the original case")
    plan_pin, job_pins = _check_jobs(tools, jobs, request)
    if create:
        _need(result["planSha256"] == plan_pin, "planner digest changed")
        references = tools.decks.write_decks(expected, tools.mesh, tools.volume)
    else:
        references = tools.decks.validate_decks(expected, tools.mesh, tools.volume)
    proof, deck_pins = _check_decks(tools, expected, references)
    _members(inputs, {"mesh", "ct"})
    _members(root, case if create else case | {"manifest.json"})
    return dict(format="direct-stitchcase-v1", ok=True, synthetic=True, launches=0,
                revision=REVISION, inputRoot=str(mount), buildSha256=build,
                ctSha256=ct["ctSha256"], requestSha256=_digest(request),
                planSha256=plan_pin, jobSha256=job_pins, deckSha256=deck_pins,
                proof=proof)


def generate(new_dir, *, build_sha256, input_root=MOUNT):
    """Write a fresh example. Retain manifestSha256 outside the output tree."""
    build = _pin(build_sha256)
    mount = _mount(input_root)
    root = _root(new_dir, new=True)
    manifest = _assemble(root, mount, build, _tools(), create=True)
    pin = _write(root / "manifest.json", _encode(manifest))
    return dict(manifest, manifestSha256=pin)


def verify(new_dir, manifest_sha256):
    """Recheck the case against an independently retained pin, without writing."""
    pin = _pin(manifest_sha256)
    root = _root(new_dir, new=False)
    path = root / "manifest.json"
    saved = _read(path)
    _need(_digest(saved) == pin, "unexpected manifest digest")
    doc = json.loads(saved)
    _need(type(doc) is dict and {"inputRoot", "buildSha256"} <= doc.keys(),
          "expected a generated case manifest")
    manifest = _assemble(root, _mount(doc["inputRoot"]), _pin(doc["buildSha256"]),
                         _tools(), create=False)
    _need(_encode(manifest) == saved == _read(path), "case metadata mismatch")
    return dict(manifest, manifestSha256=pin)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    checking = args[:1] == ["verify"]
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        epilog="Read-only recheck with example.py verify NEW_DIR MANIFEST_SHA256")
    parser.add_argument("new_dir", type=Path)
    if checking:
        parser.add_argument("manifest_sha256")
        options = parser.parse_args(args[1:])
    else:
        parser.add_argument("--build-sha256", required=True)
        parser.add_argument("--input-root", default=MOUNT)
        options = parser.parse_args(args)
    try:
        if checking:
            report = verify(options.new_dir, options.manifest_sha256)
        else:
            report = generate(options.new_dir, build_sha256=options.build_sha256,
                              input_root=options.input_root)
        print(json.dumps(report, allow_nan=False, sort_keys=True, separators=(",", ":")), flush=True)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(f"Withhold the synthetic case ({type(error).__name__}). Preserve partial files.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
