"""Black-box CLI checks for the repository's operator builder.

Supply absolute paths to a supported upstream checkout and an existing scratch
directory, both outside this repository. Only the five listed upstream text
files are opened. Build and verification use private repository copies with
their original relative layout, the current directory and absolute arguments.
Keep the generated test_runtime folder private. It retains copies for inspection.
No JavaScript runs, and no optional Reader assets are read.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import unittest


# Independent software expectations. Do not import constants from the builder.
UPSTREAM = "3d55d7247aa55248738a15c35e01be9cd0f0383a"
ORDINARY_RECEIPT = "fe7cc4f0bf223794ca4094c76ec93f74ddf4e6d34ed4ab311f9c233485ac19d2"
INPUTS = {
    "LICENSE": "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d",
    "index.html": "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b",
    "js/app.js": "4a68ae4be5f735c68ae39c3fc96460c5db4688132870ac8420e7808796d34ccd",
    "js/core.js": "43a002be3e55c0f576d6d1be092b350d3ad9562363f896c4384cf2322d9b9fed",
    "js/reader-v5.js": "43abba91ce1d8fbacd2557db422d884f0a6793c35364db4a947fc57a6d83f842",
}
APP = "3704e20b906217cc647c2efd46571832266fe837095b9606ffbf2896308d39d0"
CORE = {
    "ordinary": "1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868",
    "strict": "c3b6cb389e198d07851180bb886d9579a2a846fd68ac2b58778951f90eeb4245",
}
PARENT = {
    "ordinary": "381e1b6012188b144242e90302842765bbcad68d79dfe4e28c3342e7aa40c1c2",
    "strict": "6e6606c33f1e328ea6d99e7fb698bd5d2fa64826c13716e94aa8e20816d1004c",
}
ROOT_FILES = (
    "LICENSE", "comparison.html", "planner.mjs", "strict-index.js",
    "SPLICES.json", "prepare.py",
)
OPERATOR_FILES = ("build.py", "app.edits.json")
CONFIG = None


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def wire(doc):
    return (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf-8")


def receipt(profile):
    outputs = dict(INPUTS)
    outputs.update({
        "js/original.js": INPUTS["js/core.js"],
        "js/app.js": APP,
        "js/core.js": CORE[profile],
        "comparison.html": "76944f7dfe506ee2a75cb72e86a75f7e78166dd246af0babbb06d28eb3a8252f",
        "PLANNER-LICENSE.txt": "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c",
    })
    return {
        "upstream": UPSTREAM,
        "normalized_input_sha256": INPUTS,
        "created_sha256": outputs,
        "strict_index": profile == "strict",
        "reader_v5_sidecars": False,
        "planner": "exact",
        "planner_sha256": "25fea8482db1e0fce23b16cc379c368dee32d10188f1bace340e8c3250d4c448",
        "controls": {
            "profile": profile, "pause": False, "stop_export": True,
            "superseded_guard": True, "combined_app_sha256": APP,
            "parent_selection_sha256": PARENT[profile],
            "control_sha256": "64bc876acb12979a317fbe257f4c8d81302415ed72c7c810ad66d7ccc749856d",
            "parent_app_sha256": "fb2dc2146d5a2daaae6a3acd60878588ddb0b2b4437546b33d5906341d568114",
            "testing": "local generated cases in Node only",
        },
    }


def direct(p, kind):
    if not p.is_absolute() or ".." in p.parts or str(p).startswith(("//", "\\\\")):
        raise ValueError("use absolute direct local paths")
    for q in (*reversed(p.parents), p):
        if q == p and kind == "new":
            if os.path.lexists(q):
                raise FileExistsError("expected an unused location")
            break
        s = q.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 1024:
            raise ValueError("links and reparse points are unsupported")
        if q == p and kind == "file":
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size > 2**21:
                raise ValueError("expected a small regular single-link file")
        elif not stat.S_ISDIR(s.st_mode):
            raise ValueError("expected a directory")
    if p.resolve(strict=kind != "new") != p:
        raise ValueError("indirect path")
    return p


def directory(p):
    direct(p, "new").mkdir(mode=0o700)
    return direct(p, "dir")


def write_copy(folder, files):
    directory(folder)
    if any(name.startswith("js/") for name in files):
        directory(folder / "js")
    for name, value in files.items():
        with direct(folder / name, "new").open("xb") as stream:
            if stream.write(value) != len(value):
                raise OSError("short fixture write")
    return folder


def read(p):
    return direct(p, "file").read_bytes()


def snapshot(folder):
    """Inspect only the bounded, disposable case, never the input checkout."""
    result = {}
    def visit(parent, remaining):
        for p in direct(parent, "dir").iterdir():
            if remaining <= 0 or len(result) >= 96:
                raise ValueError("unexpected test tree")
            info = p.lstat()
            name = p.relative_to(folder).as_posix()
            identity = (info.st_dev, info.st_ino)
            if stat.S_ISDIR(info.st_mode):
                result[name] = identity
                visit(p, remaining - 1)
            else:
                result[name] = (*identity, info.st_mtime_ns, digest(read(p)))
    visit(folder, 5)
    return result


class LocalCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if CONFIG is None:
            raise unittest.SkipTest("invoke test_cli.py with --upstream and --scratch")
        operator = direct(Path(__file__).absolute().parent, "dir")
        if operator.name != "operator":
            raise ValueError("keep this test in the repository's operator directory")
        repo = direct(operator.parent, "dir")
        upstream = direct(CONFIG.upstream, "dir")
        scratch = direct(CONFIG.scratch, "dir")
        if upstream.is_relative_to(repo) or scratch.is_relative_to(repo):
            raise ValueError("choose upstream and scratch outside this repository")
        if scratch == upstream or upstream in scratch.parents:
            raise ValueError("keep scratch outside the supplied checkout")
        cls.inputs = {}
        for name, expected in INPUTS.items():
            body = read(upstream / name).replace(b"\r\n", b"\n")
            if digest(body) != expected:
                raise ValueError("unsupported checkout member " + name)
            cls.inputs[name] = body
        cls.shared = {name: read(repo / name) for name in ROOT_FILES}
        cls.local = {name: read(operator / name) for name in OPERATOR_FILES}
        cls.root = directory(scratch / ("test_runtime " + secrets.token_hex(6)))

    def setUp(self):
        self.case = directory(self.root / self._testMethodName)
        self.repo = write_copy(self.case / "repository copy", self.shared)
        self.operator = write_copy(self.repo / "operator", self.local)
        self.script = self.operator / "build.py"

    def invoke(self, *args, creates=None, refused=False):
        """Every refusal and verification must leave the whole test case intact."""
        before = snapshot(self.case)
        cmd = [sys.executable, "-I", "-B", str(self.script), *map(str, args)]
        proc = subprocess.run(cmd, cwd=Path.cwd().resolve(), input=b"",
                              capture_output=True, timeout=25, check=False)
        self.assertNotIn(b"Traceback (most recent call last)", proc.stderr)
        if refused:
            self.assertIn(proc.returncode, (1, 2), "expected a controlled refusal")
        else:
            self.assertEqual(proc.returncode, 0, "CLI failed on supported inputs")
        after = snapshot(self.case)
        if creates is not None:
            direct(creates, "dir")
            prefix = creates.relative_to(self.case).as_posix()
            after = {k: v for k, v in after.items()
                     if k != prefix and not k.startswith(prefix + "/")}
        self.assertEqual(after, before, "unexpected write outside the new product")
        return proc

    def witness(self, *args, code):
        """Produce exactly one machine-readable pin, or no stdout at all."""
        proc = self.invoke(*args, "--witness-pin", refused=code != 0)
        self.assertEqual(proc.returncode, code)
        if code:
            self.assertEqual(proc.stdout, b"")
        else:
            expected = ORDINARY_RECEIPT.encode("ascii")
            self.assertIn(proc.stdout, (expected + b"\n", expected + b"\r\n"))
            self.assertEqual(proc.stderr, b"")

    def product(self, dest, profile):
        expected = receipt(profile)
        pins = expected["created_sha256"]
        self.assertEqual(set(snapshot(dest)), set(pins) | {"selection.json", "js"})
        data = {name: read(dest / name) for name in pins}
        self.assertEqual({k: digest(v) for k, v in data.items()}, pins)
        self.assertEqual(data["LICENSE"], self.inputs["LICENSE"])
        self.assertEqual(data["js/original.js"], self.inputs["js/core.js"])
        self.assertEqual(read(dest / "selection.json"), wire(expected))
        return data

    def test_modes(self):
        lf = dict(self.inputs)
        lf["ignored.txt"] = b"unrelated"
        crlf = {k: v.replace(b"\n", b"\r\n") for k, v in lf.items()}
        products = {}
        for profile, files, flags, wrong in (
            ("ordinary", lf, (), ("--strict-index",)),
            ("strict", crlf, ("--strict-index",), ()),
        ):
            with self.subTest(profile=profile):
                source = write_copy(self.case / (profile + " source"), files)
                dest = self.case / (profile + " result")
                self.invoke(source, dest, *flags, creates=dest)
                products[profile] = self.product(dest, profile)
                self.invoke("--verify", dest, *flags)
                if profile == "ordinary":
                    self.assertEqual(digest(read(dest / "selection.json")), ORDINARY_RECEIPT)
                    self.witness("--verify", dest, code=0)
                    self.witness(source, self.case / "unwanted build", code=2)
                else:
                    self.witness("--verify", dest, code=1)
                    self.witness("--verify", dest, "--strict-index", code=2)
                self.invoke("--verify", dest, *wrong, refused=True)
                self.invoke(source, dest, *flags, refused=True)
        if len(products) == 2:
            a, b = products["ordinary"], products["strict"]
            self.assertEqual({k for k in a if a[k] != b[k]}, {"js/core.js"})

    def test_source_refusals(self):
        changed = dict(self.inputs)
        core = changed["js/core.js"]
        changed["js/core.js"] = bytes([core[0] ^ 1]) + core[1:]
        no_app = {k: v for k, v in self.inputs.items() if k != "js/app.js"}
        for label, files in (("wrong tree", {"unrelated": b"other"}),
                             ("changed core", changed), ("missing app", no_app)):
            with self.subTest(reason=label):
                source = write_copy(self.case / label, files)
                self.invoke(source, self.case / "must stay absent", refused=True)

    def test_location_refusals(self):
        source = write_copy(self.case / "upstream copy", self.inputs)
        empty = directory(self.case / "empty folder")
        occupied = write_copy(self.case / "occupied", {"keep": b"preserve"})
        for dest in (source, source / "nested", empty, occupied):
            with self.subTest(location=dest.name):
                self.invoke(source, dest, refused=True)

    def test_repository_boundaries(self):
        # Use valid source and product copies inside the *fixture* repository.
        # A refusal for an empty source would not test the location rule.
        source = write_copy(self.case / "clean source", self.inputs)
        result = self.case / "verified outside"
        self.invoke(source, result, creates=result)
        payload = self.product(result, "ordinary")
        payload["selection.json"] = read(result / "selection.json")
        self.invoke("--verify", result)

        for root in (self.repo, self.operator):
            with self.subTest(root=root.name):
                internal = write_copy(root / "internal source", self.inputs)
                product = write_copy(root / "internal result", payload)
                self.product(product, "ordinary")
                self.invoke(internal, self.case / "unwanted output", refused=True)
                self.invoke(source, root / "new product", refused=True)
                self.invoke("--verify", product, refused=True)
                self.invoke(root, self.case / "unwanted output", refused=True)
                self.invoke(source, root, refused=True)
                self.invoke("--verify", root, refused=True)

        # A former sibling of the script directory is now inside the repository.
        parent = self.operator / ".."
        self.invoke(parent / "internal source", self.case / "unwanted output", refused=True)
        self.invoke(source, parent / "legacy product", refused=True)
        self.witness("--verify", parent / "internal result", code=1)

    def test_shared_builder_pin(self):
        # A harmless extra empty line changes the normalized source identity.
        shared = dict(self.shared)
        shared["prepare.py"] += b"\n"
        other = write_copy(self.case / "changed repository", shared)
        self.script = write_copy(other / "operator", self.local) / "build.py"
        source = write_copy(self.case / "supported source", self.inputs)
        self.invoke(source, self.case / "must stay absent", refused=True)

    def test_verification_refusals(self):
        source = write_copy(self.case / "source", self.inputs)
        dest = self.case / "known good"
        self.invoke(source, dest, creates=dest)
        files = self.product(dest, "ordinary")
        files["selection.json"] = read(dest / "selection.json")
        bad_pin = receipt("ordinary")
        bad_pin["created_sha256"]["js/app.js"] = "0" * 64
        altered = files["js/core.js"] + b" "
        forged = receipt("ordinary")
        forged["created_sha256"]["js/core.js"] = digest(altered)
        for label, replacement in (
            ("bad receipt", {"selection.json": wire(bad_pin)}),
            ("changed body", {"js/core.js": altered}),
            ("retagged body", {"selection.json": wire(forged), "js/core.js": altered}),
            ("partial pair", {"js/core.js": None}),
            ("extra file", {"unused.txt": b"ignore me"}),
        ):
            with self.subTest(reason=label):
                copy = dict(files)
                for key, payload in replacement.items():
                    if payload is None:
                        del copy[key]
                    else:
                        copy[key] = payload
                folder = write_copy(self.case / label, copy)
                self.invoke("--verify", folder, refused=True)
                if label in ("bad receipt", "changed body", "retagged body"):
                    self.witness("--verify", folder, code=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--upstream", required=True, type=Path,
                        help="absolute path to a supported InkTab checkout outside the repository")
    parser.add_argument("--scratch", required=True, type=Path,
                        help="existing absolute directory outside the repository for test copies")
    CONFIG = parser.parse_args()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
