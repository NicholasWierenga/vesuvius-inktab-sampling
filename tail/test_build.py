"""Run with Python -I -B test_build.py --source ABS_EXISTING --work ABS_NEW.

Read only the five named source files and the trusted sibling fast_tail.py.
Run its parser in process on disposable direct children of a fresh private
directory. Keep every generated folder. No JS, network or application launch.
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import stat
import sys
from types import ModuleType


PINS = {
    "LICENSE": "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d",
    "PLANNER-LICENSE.txt": "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c",
    "index.html": "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b",
    "js/app.js": "3704e20b906217cc647c2efd46571832266fe837095b9606ffbf2896308d39d0",
    "js/core.js": "1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868",
}
MARK = "fast-tail.json"
CODE = ("index.html", "js/app.js", "js/core.js")


def need(ok, case):
    if not ok:
        raise AssertionError(case)


def direct(path):
    need(path.is_absolute() and ".." not in path.parts, "absolute path")
    if os.name == "nt":
        need(len(path.drive) == 2 and path.drive.endswith(":"), "local path")
        for part in path.parts[1:]:
            bad = os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
            need(not bad and ":" not in part and not part.endswith((" ", ".")), "path spelling")
    else:
        need(path.anchor == "/", "local path")


def folder(path):
    direct(path)
    for p in (*reversed(path.parents), path):
        s = p.lstat()
        need(stat.S_ISDIR(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400, "directory")
    need(path.resolve(strict=True) == path, "directory alias")
    return s.st_dev, s.st_ino


def read(path):
    folder(path.parent)
    a = path.lstat()
    need(stat.S_ISREG(a.st_mode) and a.st_nlink == 1 and not getattr(a, "st_file_attributes", 0) & 0x400
         and 0 < a.st_size <= (1 << 20), "direct small file")
    with path.open("rb") as f:
        need(os.path.samestat(a, os.fstat(f.fileno())), "handle")
        value = f.read(a.st_size + 1)
    b = path.lstat()
    need(os.path.samestat(a, b) and a.st_size == len(value) == b.st_size
         and a.st_mtime_ns == b.st_mtime_ns, "stable file")
    return (a.st_dev, a.st_ino, a.st_mtime_ns), value


def run(source, work):
    need(sys.flags.isolated and sys.dont_write_bytecode, "use -I -B")
    direct(source)
    direct(work)
    need(work.name and not work.is_relative_to(source) and not source.is_relative_to(work), "separate trees")
    src_id = folder(source)
    parent_id = folder(work.parent)
    need(all((p.stat().st_dev, p.stat().st_ino) != src_id for p in work.parents), "source ancestor")
    need(not os.path.lexists(work), "work must be new")
    original = {k: read(source / k) for k in PINS}
    lf = {k: v.replace(b"\r\n", b"\n") for k, (_, v) in original.items()}
    need({k: sha256(v).hexdigest() for k, v in lf.items()} == PINS, "selected source pins")
    sibling = Path(__file__).with_name("fast_tail.py")
    module = ModuleType("fast_tail")
    module.__file__ = str(sibling)
    exec(compile(read(sibling)[1], str(sibling), "exec", dont_inherit=True), vars(module))
    need(module._TAIL_PINS == PINS, "CLI input list")

    need(folder(work.parent) == parent_id, "work parent")
    work.mkdir(mode=0o700)
    root_id, known = folder(work), {}
    counts = {"checked": 0, "created": 0, "verified": 0, "refused": 0}

    def guard():
        need(folder(work) == root_id, "work identity")

    empty = work / "empty"
    guard()
    empty.mkdir(mode=0o700)
    empty_id = folder(empty)

    def snapshot(tree, names):
        guard()
        need(tree.parent == work and set(names) <= set(PINS) | {MARK, "stray.txt"}, "fixture scope")
        ids = (folder(tree), folder(tree / "js"))
        need(set(os.listdir(tree)) == {Path(n).parts[0] for n in names}, "top entries")
        need(set(os.listdir(tree / "js")) == {n[3:] for n in names if n.startswith("js/")}, "script entries")
        return ids, {k: read(tree / k) for k in names}

    def unchanged():
        guard()
        need(set(os.listdir(work)) == {p.name for p in known} | {empty.name}, "work entries")
        need(folder(empty) == empty_id and not os.listdir(empty), "existing empty folder changed")
        for tree, before in known.items():
            need(snapshot(tree, before[1]) == before, "fixture changed")
        need(folder(source) == src_id and {k: read(source / k) for k in PINS} == original, "source changed")

    def fixture(label, bodies):
        guard()
        tree = work / label
        need(tree.parent == work and label.isalpha() and set(bodies) <= set(PINS) | {MARK, "stray.txt"},
             "fixture names")
        tree.mkdir(mode=0o700)
        guard()
        tree_id = folder(tree)
        (tree / "js").mkdir(mode=0o700)
        js_id = folder(tree / "js")
        for name, body in bodies.items():
            guard()
            need(folder(tree) == tree_id and folder(tree / "js") == js_id, "fixture ancestry")
            with (tree / name).open("xb") as f:
                need(f.write(body) == len(body), "fixture write")
        known[tree] = snapshot(tree, bodies)
        need({k: v for k, (_, v) in known[tree][1].items()} == bodies, "fixture readback")
        return tree

    def invoke(case, src, args, *, action="refused", reason="", opt_in=True):
        unchanged()
        need(src in known and src.parent == work, "CLI source scope")
        for path in (a for a in args if isinstance(a, Path)):
            need(".." not in path.parts and (path == work or path.parent in (work, src)), "CLI target scope")
        argv = (["--five-seven"] if opt_in else []) + ["--source", str(src)] + list(map(str, args))
        out, err, status = StringIO(), StringIO(), None
        with redirect_stdout(out), redirect_stderr(err):
            try:
                need(module._tail_main(argv) is None, case)
            except SystemExit as exc:
                status = exc.code
        if action == "refused":
            need(status == 2 and err.getvalue() and reason in err.getvalue() and not out.getvalue(), case)
        else:
            need(status is None and not err.getvalue(), case)
            if action == "created":
                dest = args[1]
                need(dest.parent == work and dest not in known, "fresh result")
                known[dest] = snapshot(dest, set(PINS) | {MARK})
        unchanged()
        counts[action] += 1
        return out.getvalue().strip()

    def build(label, raw):
        src = fixture(label, raw)
        dest = work / (label + "out")
        checked = invoke(label, src, ["--check"], action="checked")
        created = invoke(label, src, ["--output", dest], action="created")
        verified = invoke(label, src, ["--verify", dest], action="verified")
        files = {k: value for k, (_, value) in known[dest][1].items()}
        record = json.loads(files[MARK])
        need(record["format"] == "fast-tail-derivative-1" and record["source_lf_sha256"] == PINS,
             "derivative identity")
        need(record["created_sha256"] == {k: sha256(files[k]).hexdigest() for k in PINS}, "output digests")
        for k in PINS:
            if k in CODE:
                need(files[k] != lf[k] and b"\r" not in files[k], "changed LF source")
            else:
                need(files[k] == raw[k], "notice preservation")
        suffix = " fast-tail derivative. Receipt SHA-256 " + sha256(files[MARK]).hexdigest()
        need((checked, created, verified) == tuple(prefix + suffix for prefix in
             ("Checked in memory", "Created and verified", "Verified")), "CLI receipt")
        return src, dest, files

    src, dest, product = build("lf", lf)
    _, _, alternate = build("crlf", {k: v.replace(b"\n", b"\r\n") for k, v in lf.items()})
    need(all(product[k] == alternate[k] for k in CODE), "line endings")
    out = ["--output", work / "unused"]
    invoke("explicit opt-in", src, out, opt_in=False, reason="--five-seven")
    invoke("existing empty", src, ["--output", empty], reason="unused destination")
    invoke("existing derivative", src, ["--output", dest], reason="unused destination")
    invoke("nested", src, ["--output", src / "nested"], reason="separate directory trees")
    invoke("ancestor", src, ["--output", work], reason="separate directory trees")
    invoke("ambiguous mode", src, ["--check", *out])
    missing = fixture("missing", {k: v for k, v in lf.items() if k != "js/app.js"})
    invoke("missing script", missing, out)
    for key, label in (("js/core.js", "wrongcore"), ("js/app.js", "wrongapp")):
        changed = fixture(label, {**lf, key: lf[key] + b" "})
        invoke("bad script pin", changed, out, reason="Unsupported ordinary input")
        invoke("changed original", changed, ["--verify", dest], reason="Unsupported ordinary input")

    def reject_copy(label, files, reason):
        tree = fixture(label, files)
        invoke(label, src, ["--verify", tree], reason=reason)

    changed = {**product, "js/core.js": product["js/core.js"] + b" "}
    claim = json.loads(product[MARK])
    claim["created_sha256"]["js/core.js"] = sha256(changed["js/core.js"]).hexdigest()
    altered = (json.dumps(claim, indent=2, sort_keys=True) + "\n").encode()
    reject_copy("edited", changed, "differs")
    reject_copy("receipt", {**product, MARK: altered}, "receipt")
    reject_copy("paired", {**changed, MARK: altered}, "receipt")
    reject_copy("extra", {**product, "stray.txt": b"generated\n"}, "unexpected")
    reject_copy("partial", {k: v for k, v in product.items() if k != "index.html"}, "unexpected")
    unchanged()
    return {"passed": True, "source_unchanged": True, "notices_preserved": True, **counts}


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    for arg in ("--source", "--work"):
        parser.add_argument(arg, type=Path, action="append", required=True)
    args = parser.parse_args()
    if len(args.source) != 1 or len(args.work) != 1:
        parser.error("Supply each directory once.")
    try:
        result = run(args.source[0], args.work[0])
    except AssertionError as exc:
        parser.error("Test failed at " + str(exc))
    except Exception:
        parser.error("Cannot complete local build checks. Preserve any partial fixtures.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
