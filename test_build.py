"""Offline assembly tests. Run with python -B test_build.py -v.

All checkout files and optional reader assets are invented. The adapter's
own files keep their real integrity checks. The synthetic core consists of
numbered comments and is never executed as an application.
"""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("adapter_under_test", HERE / "prepare.py")
prepare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def blob(data):
    header = ("blob %d\0" % len(data)).encode("ascii")
    return len(data), hashlib.sha1(header + data, usedforsecurity=False).hexdigest()


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.is_dir(), p.stat().st_mtime_ns,
            sha(p.read_bytes()) if p.is_file() else None) for p in root.rglob("*")}


def write(root, records):
    for name, data in records.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def core(count=514):
    return b"".join(b"// generated line %04d\n" % i for i in range(1, count + 1))


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="adapter tests ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "invented source"
        self.adapter = self.root / "adapter copy"
        self.required = {
            "index.html": b"<p>Generated example</p>\n",
            "LICENSE": b"Synthetic license placeholder\n",
            "js/app.js": b"// generated outer script\n",
            "js/core.js": core(),
            "js/reader-v5.js": b"// generated reader placeholder\n",
        }
        self.extra = {
            "v5/LICENSE": b"Generated optional text\n",
            "v5/slots.json": b'{"generated":true}\n',
            # Binary CRLF must survive intact, including the embedded zero.
            "v5/graph.bin": b"\x00\xff\r\n\x01\n\r\x03\x00",
        }
        self.assertEqual(set(prepare.REQUIRED), set(self.required))
        self.assertEqual(set(prepare.SIDECARS), set(self.extra))
        self.stock_core_pin = prepare.REQUIRED["js/core.js"]
        self.pins = {k: sha(data) for k, data in self.required.items()}
        write(self.source, self.required)
        write(self.source, {"notes.txt": b"ignore", "js/unused.js": b"ignore",
                            ".cache/transient": b"ignore", "js/original.js": b"stale",
                            "comparison.html": b"stale", "selection.json": b"stale"})
        assets = ("LICENSE", "planner.mjs", "reference.mjs", "comparison.html",
                  "strict-index.js", "SPLICES.json")
        write(self.adapter, {k: (HERE / k).read_bytes() for k in assets})
        replacement = patch.multiple(
            prepare, HERE=self.adapter, COMMIT="generated-assembly-test",
            REQUIRED=self.pins, SIDECARS={k: blob(v) for k, v in self.extra.items()})
        replacement.start()
        self.addCleanup(replacement.stop)

    def run_cli(self, target, *options, status=0, bind_recipe=True):
        """Call the actual argument parser, build and reporting path in process."""
        before = (snapshot(self.source), snapshot(self.adapter))
        original = prepare.checked

        def checked(folder, name, pin):
            data = original(folder, name, pin)
            if name == "SPLICES.json" and bind_recipe:
                # Verify the adapter's unchanged recipe first. Translate only
                # its source identity for this run on generated line markers.
                recipe = json.loads(data)
                self.assertEqual(recipe["stock_sha256"], self.stock_core_pin)
                self.assertEqual(recipe["line_count"], 514)
                recipe["stock_sha256"] = self.pins["js/core.js"]
                return json.dumps(recipe).encode("utf8")
            return data

        out, err = io.StringIO(), io.StringIO()
        argv = ["prepare.py", str(self.source), str(target), *options]
        with patch.object(sys, "argv", argv), patch.object(prepare, "checked", checked), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                prepare.main()
            except SystemExit as e:
                code = e.code
            else:
                code = 0
        self.assertEqual(code, status, err.getvalue())
        self.assertEqual(before, (snapshot(self.source), snapshot(self.adapter)))
        if status:
            self.assertFalse(out.getvalue())
            self.assertTrue(err.getvalue())
            return err.getvalue()
        self.assertFalse(err.getvalue())
        return out.getvalue()

    def refused(self, *options, message=None, bind_recipe=True, status=1):
        target = self.root / "must stay absent"
        error = self.run_cli(target, *options, status=status, bind_recipe=bind_recipe)
        if message is not None:
            self.assertIn(message, error)
        self.assertFalse(target.exists())

    def assert_result(self, target, planner, strict, sidecars=False):
        data = files(target)
        report = json.loads(data.pop("selection.json"))
        expected = dict(self.required)
        expected["js/original.js"] = expected.pop("js/core.js")
        for dest, src in (("comparison.html", "comparison.html"), ("PLANNER-LICENSE.txt", "LICENSE")):
            expected[dest] = (HERE / src).read_bytes().replace(b"\r\n", b"\n")
        if sidecars:
            expected.update(self.extra)
        self.assertEqual(set(data), set(expected) | {"js/core.js"})
        for name, value in expected.items():
            self.assertEqual(data[name], value, name)
        self.assertEqual({p.name for p in target.iterdir() if p.is_dir()},
                         {"js", "v5"} if sidecars else {"js"})
        self.assertFalse((target / "INCOMPLETE").exists())

        module = "planner.mjs" if planner == "exact" else "reference.mjs"
        source = (HERE / module).read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(report, {
            "upstream": "generated-assembly-test", "planner": planner,
            "strict_index": strict, "reader_v5_sidecars": sidecars,
            "planner_sha256": sha(source), "normalized_input_sha256": self.pins,
            "created_sha256": {name: sha(value) for name, value in data.items()},
        })
        self.assertIs(report["strict_index"], strict)
        self.assertIs(report["reader_v5_sidecars"], sidecars)
        self.assertNotIn(str(self.root), json.dumps(report).replace("\\\\", "\\"))

        result = data["js/core.js"]
        self.assertNotIn(b"\r\n", result)
        self.assertNotIn(b"export function planChunks(", result)
        embedded = source.replace(b"export function planChunks(", b"function planChunks(")
        self.assertEqual(result.count(embedded), 1)
        self.assertEqual(result.count(b"const plan = planTileSources("), 1)
        self.assertEqual(result.count(b"const at = (z, y, x) =>"), 1)
        self.assertEqual(b"No bytes for a listed CT block" in result, not strict)
        removed = set(range(195, 202)) | {203}
        helper = (HERE / "strict-index.js").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(result.count(helper), int(strict))
        if strict:
            removed.update((*range(77, 84), *range(104, 108), 126, *range(129, 137), 138))
            recipe = json.loads((HERE / "SPLICES.json").read_bytes())
            def line(i):
                return b"// generated line %04d\n" % i
            for key, text in recipe.items():
                if key.startswith(("after_", "replace_")):
                    block = text.encode("utf8")
                    self.assertEqual(result.count(block), 1, key)
                    if key.startswith("replace_"):
                        endpoints = [int(n) for n in key.split("_")[1:]]
                        self.assertIn(line(endpoints[0]-1) + block + line(endpoints[-1]+1),
                                      result, key)
                    elif key[6:].isdigit():
                        i = int(key[6:])
                        self.assertIn(line(i) + block + line(i+1), result, key)
                    else:
                        start = result.index(b"const plan = planTileSources(")
                        self.assertTrue(result.startswith(block, result.index(b"\n", start)+1), key)
        kept = [int(i) for i in re.findall(rb"^// generated line (\d+)$", result, re.M)]
        self.assertEqual(kept, [i for i in range(1, 515) if i not in removed])
        self.assertLess(result.index(b"line 0004"), result.index(embedded))
        self.assertLess(result.index(embedded), result.index(b"line 0005"))

    def test_default_and_both_planners_with_optional_strict_index(self):
        for planner, strict, flags in (
            ("exact", False, ()),
            ("direct", False, ("--planner", "direct")),
            ("exact", True, ("--strict-index", "--planner", "exact")),
            ("direct", True, ("--planner", "direct", "--strict-index")),
        ):
            with self.subTest(planner=planner, strict=strict):
                dest = self.root / (planner + str(strict))
                text = self.run_cli(dest, *flags)
                self.assertIn("Reader V5 will be unavailable", text)
                self.assertIn("Using " + planner, text)
                self.assert_result(dest, planner, strict)

    def test_v5_binary_preservation_text_normalization_and_reproducibility(self):
        write(self.source, self.extra | {"v5/unused.dat": b"ignore this"})
        a, b = self.root / "lf", self.root / "crlf"
        self.assertNotIn("unavailable", self.run_cli(a, "--strict-index"))
        self.assert_result(a, "exact", True, True)
        for root in (self.source, self.adapter):
            for p in root.rglob("*"):
                if p.is_file() and p.suffix != ".bin":
                    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.run_cli(b, "--strict-index")
        self.assert_result(b, "exact", True, True)
        self.assertEqual(files(a), files(b))

    def test_does_not_replace_existing_outputs_or_create_nested_ones(self):
        empty, occupied, file = (self.root / s for s in ("empty", "occupied", "file"))
        empty.mkdir()
        write(occupied, {"keep": b"preserve this"})
        file.write_bytes(b"preserve this")
        for dest in (empty, occupied, file, self.source, self.source / "nested",
                     self.source / "js" / ".." / "nested", self.adapter / "nested",
                     self.root / "absent parent" / "candidate"):
            with self.subTest(dest=dest):
                before = snapshot(self.root)
                self.run_cli(dest, status=1)
                self.assertEqual(snapshot(self.root), before)

    def test_input_drift_and_missing_files(self):
        for name, body in self.required.items():
            with self.subTest(name=name):
                path = self.source / name
                path.write_bytes(bytes([body[0] ^ 1]) + body[1:])
                self.refused(message="Unsupported " + name)
                path.unlink()
                self.refused()
                path.write_bytes(body)
        (self.source / "index.html").write_bytes(b"a" * (2**20 + 1))
        self.refused(message="small ordinary file")

    def test_optional_v5_folder_must_be_complete_and_unchanged(self):
        write(self.source, self.extra)
        for name, value in self.extra.items():
            with self.subTest(name=name):
                p = self.source / name
                p.unlink()
                self.refused()
                p.write_bytes(value[:-1] + bytes([value[-1] ^ 1]))
                self.refused(message="differs from")
                p.write_bytes(value)

    def test_adapter_drift_in_each_selected_asset(self):
        for name, flags in (("planner.mjs", ()), ("reference.mjs", ("--planner", "direct")),
                            ("comparison.html", ()), ("LICENSE", ()),
                            ("strict-index.js", ("--strict-index",)),
                            ("SPLICES.json", ("--strict-index",))):
            with self.subTest(name=name):
                p = self.adapter / name
                original = p.read_bytes()
                p.write_bytes(original + b" ")
                self.refused(*flags, message="Unsupported " + name)
                p.write_bytes(original)

    def test_wrong_recipe_binding_and_unexpected_line_count(self):
        self.refused("--strict-index", message="strict source revision changed", bind_recipe=False)
        shorter = core(513)
        (self.source / "js/core.js").write_bytes(shorter)
        self.pins["js/core.js"] = sha(shorter)
        self.refused(message="core revision changed")

    def test_direct_build_can_omit_unselected_adapter_assets(self):
        for name in ("planner.mjs", "SPLICES.json", "strict-index.js"):
            (self.adapter / name).unlink()
        dest = self.root / "direct only"
        self.run_cli(dest, "--planner", "direct")
        self.assert_result(dest, "direct", False)
        self.refused()
        self.refused("--planner", "direct", "--strict-index")

    def test_missing_or_ambiguous_planner_entry(self):
        for count in (0, 2):
            with self.subTest(entries=count):
                fake = b"// generated planner\n" + count * b"export function planChunks() {}\n"
                write(self.adapter, {"invented.mjs": fake})
                with patch.dict(prepare.PLANNER, {"exact": ("invented.mjs", sha(fake))}):
                    self.refused("--planner", "exact", message="Unexpected planner entry")

    def test_invalid_cli_arguments(self):
        self.refused("--planner", "unknown", status=2)
        self.refused("--strict-index=false", status=2)

    def test_failed_readback_retains_marker_and_blocks_retry(self):
        original = Path.read_bytes
        for name, visit in (("js/core.js", 1), ("selection.json", 1), ("js/core.js", 2)):
            with self.subTest(name=name, visit=visit):
                dest = self.root / (Path(name).stem + str(visit))
                seen = 0

                def fault(p):
                    nonlocal seen
                    actual = original(p)
                    if p == dest / name:
                        seen += 1
                        if seen == visit:
                            return b"{}\n"
                    return actual

                with patch.object(Path, "read_bytes", fault):
                    self.run_cli(dest, status=1)
                self.assertEqual(seen, visit)
                self.assertTrue((dest / "INCOMPLETE").is_file())
                before = snapshot(dest)
                self.run_cli(dest, status=1)
                self.assertEqual(snapshot(dest), before)


if __name__ == "__main__":
    unittest.main()
