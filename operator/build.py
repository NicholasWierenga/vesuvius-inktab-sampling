"""Build and verify a separate InkTab copy with exact sampling and run-bound exports."""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parent
LIMIT = 1 << 20
# Software identities only. The receipt is independent of local paths and time.
COMMIT = "3d55d7247aa55248738a15c35e01be9cd0f0383a"
REQUIRED = {
    "index.html": "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b",
    "LICENSE": "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d",
    "js/app.js": "4a68ae4be5f735c68ae39c3fc96460c5db4688132870ac8420e7808796d34ccd",
    "js/core.js": "43a002be3e55c0f576d6d1be092b350d3ad9562363f896c4384cf2322d9b9fed",
    "js/reader-v5.js": "43abba91ce1d8fbacd2557db422d884f0a6793c35364db4a947fc57a6d83f842"
}
SHARED = {
    "prepare.py": "908fcf518c7a304fed2d7dded77af43f095202a63a6f0c9b3d64b1e31760f71c",
    "LICENSE": "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c",
    "planner.mjs": "25fea8482db1e0fce23b16cc379c368dee32d10188f1bace340e8c3250d4c448",
    "strict-index.js": "2a0def7cf5d6af432d1c5f8b81247b7c615dc615efa105c421acd5192d8b7362",
    "SPLICES.json": "183b3e50c2a9c8b41c49ad7d2461d264d69d21fd5afebccfde455e54e9a6a85e",
    "comparison.html": "76944f7dfe506ee2a75cb72e86a75f7e78166dd246af0babbb06d28eb3a8252f",
}
LOCAL = {
    "app.edits.json": "434b93a11e811fb94d6d2dcf0409889cb2294691ecc9c2922d0b01a10deb722a"
}
APP = "3704e20b906217cc647c2efd46571832266fe837095b9606ffbf2896308d39d0"
LISTING_UPDATE = "64bc876acb12979a317fbe257f4c8d81302415ed72c7c810ad66d7ccc749856d"
PRIOR_APP = "fb2dc2146d5a2daaae6a3acd60878588ddb0b2b4437546b33d5906341d568114"
PARENT = {
    "ordinary": "381e1b6012188b144242e90302842765bbcad68d79dfe4e28c3342e7aa40c1c2",
    "strict": "6e6606c33f1e328ea6d99e7fb698bd5d2fa64826c13716e94aa8e20816d1004c"
}
RECEIPT = {
    "ordinary": "fe7cc4f0bf223794ca4094c76ec93f74ddf4e6d34ed4ab311f9c233485ac19d2",
    "strict": "6913b7453270d770217fe1e00d0f0f8dd82be6a4cb4530c66cb8ec83ee459e47"
}
PAYLOAD = set(REQUIRED) | {"comparison.html", "js/original.js", "PLANNER-LICENSE.txt"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local(path):
    """Use direct, unambiguous paths in a stationary local workspace."""
    raw = Path(path)
    if os.name == "nt":
        require(not raw.drive or (len(raw.drive) == 2 and raw.drive[1] == ":" and raw.is_absolute()),
                "Choose an ordinary local drive path.")
        parts = raw.parts[1:] if raw.anchor else raw.parts
        for part in parts:
            if part not in ("..", "."):
                reserved = os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
                require(":" not in part and not part.endswith((" ", ".")) and not reserved,
                        "Ambiguous Windows path.")
    answer = Path(os.path.abspath(raw))
    require(raw.resolve(strict=False) == answer, "Use direct paths without aliases.")
    return answer


def direct(path, directory):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    require(kind(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 0x400),
            f"Expected a direct {'folder' if directory else 'file'} at {path.name}.")
    if not directory:
        require(st.st_nlink == 1 and st.st_size <= LIMIT, f"Unexpected size or link at {path.name}.")
    return st


def folder(root):
    for node in (*reversed(root.parents), root):
        direct(node, True)
    require(root.is_absolute() and root.resolve(strict=True) == root, "Indirect directory.")
    return root


def read(path):
    folder(path.parent)
    first = direct(path, False)
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        require(os.path.samestat(first, opened), "Input file identity changed.")
        data = f.read(LIMIT + 1)
    last = direct(path, False)
    require(os.path.samestat(first, last) and first.st_size == last.st_size == len(data)
            and first.st_mtime_ns == last.st_mtime_ns, f"File changed during read: {path.name}")
    return data


def pinned(root, expected):
    # Only these named text files are inputs. Do not traverse optional assets.
    result = {}
    for name, pin in expected.items():
        data = read(root / name).replace(b"\r\n", b"\n")
        require(digest(data) == pin, f"Unsupported {name}. Check revision and kit contents.")
        result[name] = data
    return result


def application(source, changes):
    """A pair copies a UTF-8 byte span from stock. A string inserts new text."""
    result = bytearray()
    for entry in json.loads(changes):
        if isinstance(entry, str):
            result.extend(entry.encode("utf-8"))
        else:
            begin, size = entry
            require(0 <= begin < begin + size <= len(source), "Invalid application source span.")
            result.extend(source[begin:begin + size])
    require(digest(result) == APP, "Application differs from the supported build.")
    return bytes(result)


def load_assets():
    """Reuse the existing sampler and license without updating the root."""
    require(HERE.name == "operator", "Install this folder as operator/ under the sampler root.")
    return {**pinned(REPOSITORY, SHARED), **pinned(HERE, LOCAL)}


def sampler_engine(assets):
    """Load only this release's checked, local sampler.

    Compile the verified bytes directly. No module search or CLI entry point
    is involved. Files from the upstream checkout are always treated as data.
    """
    source = assets["prepare.py"]
    require(digest(source) == SHARED["prepare.py"], "Unsupported sampler source.")
    location = str(REPOSITORY / "prepare.py")
    scope = {"__file__": location, "__name__": "_pinned_sampler"}
    exec(compile(source, location, "exec", dont_inherit=True), scope)
    require(scope["COMMIT"] == COMMIT and scope["REQUIRED"] == REQUIRED,
            "Sampler and operator target different upstream files.")
    return scope["integrate"]


def integrate(core, assets, strict_index):
    sampler = sampler_engine(assets)
    return sampler(core, assets["planner.mjs"], strict_index)


SAMPLED_SHA256 = {
    False: "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af",
    True: "cd44a340588efb93568c8209a84fff47ebbe6b4fc7dbc946729206a74a7a69fb",
}
OUTPUT_SHA256 = {
    False: "1dc7000b7d2e3f4f4fa9e07c076e11ded88b3b582a23c4ac4d59cba611caf868",
    True: "c3b6cb389e198d07851180bb886d9579a2a846fd68ac2b58778951f90eeb4245",
}

# Local additions only. Capture the effective settings after the depth
# override and settle both directions before propagating the first failure.
_SETTINGS = b'''  if (!Array.isArray(shifts) && !ArrayBuffer.isView(shifts)) throw Error("Invalid depth shifts");
  shifts = Array.from(shifts);
  if (!shifts.length || !shifts.every(Number.isFinite)) throw Error("Invalid depth shifts");
  if (!Number.isSafeInteger(ahead) || ahead < 1) throw Error("Invalid tile concurrency");
  Object.freeze(shifts);
  const execution = Object.freeze({model, shifts});
  let broken = false, reason;
  async function paired(tasks) {
    try { return await Promise.all(tasks); }
    catch (error) {
      if (!broken) reason = error;
      broken = true;
      await Promise.allSettled(tasks);
      throw error;
    }
  }'''

_COUNTER = b'''  let processed = 0;
  Object.defineProperty(res,"total",{writable:false, configurable:false});'''

_PROGRESS = b'Object.defineProperty(res,"done",{value:++processed,writable:false})'
_WORKER = b'async () => { try { await work(); } catch (error) { if (!broken) reason = error; broken = true; } }'
_COMPLETE = b'''  if (broken) throw reason;
  Object.defineProperty(res,"done",{value:processed,writable:false,configurable:false});
  if (!res.total || res.done !== res.total) {
    throw Object.assign(new Error("Sheet incomplete"), {name: signal?.aborted ? "AbortError" : "IncompleteError", done:res.done, total:res.total});
  }
  Object.defineProperty(res, "execution", {value:execution, enumerable:true});'''

_SCORE = (
    b'  if (("done" in r || "total" in r) && (!Number.isSafeInteger(r.total) || '
    b'r.total <= 0 || r.done !== r.total)) throw Error("Incomplete sheet cannot be scored");'
)


def detector(sampled_core: bytes, strict_index: bool = False) -> bytes:
    """Return the verified combined core for one exact, already sampled profile."""
    if type(sampled_core) is not bytes or type(strict_index) is not bool:
        raise TypeError("Expected immutable core bytes and a boolean strict_index.")
    if digest(sampled_core) != SAMPLED_SHA256[strict_index]:
        raise ValueError("Unsupported sampled core or mismatched index profile.")

    # The two sampled profiles have different prefixes. All row numbers
    # below are zero-based relative to the detector declaration. Preserve
    # every byte outside the edits, including the original final newline.
    rows = sampled_core.split(b"\n")
    start = 734 if strict_index else 580

    def append(row, code):
        rows[start + row] += b"\n" + code

    def splice(row, first, past, code):
        line = rows[start + row]
        rows[start + row] = line[:first] + code + line[past:]

    append(1, _SETTINGS)
    append(4, _COUNTER)
    splice(5, 2, 2, b"if (!signal?.aborted) ")
    splice(12, 29, 40, b"paired")
    for row in (7, 10, 11, 12):
        append(row, b"        if (broken) return;")
    splice(18, 6, 16, _PROGRESS)

    # Replace the worker before the earlier concurrency expression so that
    # both half-open byte ranges refer to the same original input line.
    splice(21, 50, 54, _WORKER)
    splice(21, 41, 46, b"Math.min(ahead, res.total)")
    append(21, _COMPLETE)
    append(30, _SCORE)

    result = b"\n".join(rows)
    if digest(result) != OUTPUT_SHA256[strict_index]:
        raise ValueError("Detector changes did not produce the expected core.")
    return result


def report(payload, profile):
    return {
        "controls": {
            "combined_app_sha256": APP,
            "control_sha256": LISTING_UPDATE,
            "parent_app_sha256": PRIOR_APP,
            "parent_selection_sha256": PARENT[profile],
            "pause": False,
            "profile": profile,
            "stop_export": True,
            "superseded_guard": True,
            "testing": "local generated cases in Node only",
        },
        "created_sha256": {name: digest(body) for name, body in payload.items()},
        "normalized_input_sha256": REQUIRED,
        "planner": "exact",
        "planner_sha256": SHARED["planner.mjs"],
        "reader_v5_sidecars": False,
        "strict_index": profile == "strict",
        "upstream": COMMIT,
    }


def receipt_bytes(payload, profile):
    body = (json.dumps(report(payload, profile), sort_keys=True, indent=2) + "\n").encode("utf-8")
    require(digest(body) == RECEIPT[profile], "Output does not match the selected release.")
    return body


def assemble(inputs, assets, profile):
    strict = profile == "strict"
    original = inputs["js/core.js"]
    sampled = integrate(original, assets, strict)
    result = dict(inputs)
    result["js/original.js"] = original
    result["js/core.js"] = detector(sampled, strict)
    result["js/app.js"] = application(inputs["js/app.js"], assets["app.edits.json"])
    result["PLANNER-LICENSE.txt"] = assets["LICENSE"]
    result["comparison.html"] = assets["comparison.html"]
    result["selection.json"] = receipt_bytes(result, profile)
    return result


def outside(path):
    """Keep third-party checkouts out of the entire release, including its root."""
    path = local(path)
    require(not path.is_relative_to(REPOSITORY) and not REPOSITORY.is_relative_to(path),
            "Use separate folders outside the sampler repository.")
    return path


def verify(root, profile, building=False):
    """Check all nine files by exact bytes, including a pinned external receipt."""
    root = folder(outside(root))
    expected = PAYLOAD | {"selection.json"}
    if building:
        expected.add("INCOMPLETE")
    for sub in ("", "js"):
        base = folder(root / sub)
        wanted = {Path(name).name for name in expected if str(Path(name).parent) == (sub or ".")}
        if not sub:
            wanted.add("js")
        require({f.name for f in base.iterdir()} == wanted, "Unexpected or missing output files.")
    receipt = read(root / "selection.json")
    require(digest(receipt) == RECEIPT[profile], f"Expected the {profile} release receipt.")
    manifest = json.loads(receipt)
    for name in sorted(PAYLOAD):
        current = digest(read(root / name))
        require(current == manifest["created_sha256"][name], f"Output mismatch at {name}.")
    require(read(root / "selection.json") == receipt, "Receipt changed during verification.")
    return manifest


def new_child(base, name):
    folder(base)
    target = base / name
    require(target.resolve(strict=False) == target and not os.path.lexists(target),
            f"An unused, direct path is required for {name}.")
    return target


def write_new(path, body):
    target = new_child(path.parent, path.name)
    with target.open("xb") as out:
        if out.write(body) != len(body):
            raise OSError("Short write.")
        out.flush()
        os.fsync(out.fileno())
    require(read(target) == body, f"Readback failed for {target.name}.")


def build(source, destination, profile):
    source = folder(outside(source))
    dest = outside(destination)
    require(not dest.is_relative_to(source), "Use a new folder outside the source.")
    new_child(dest.parent, dest.name)

    # Prepare both scripts and verify the entire planned output before mkdir.
    inputs = pinned(source, REQUIRED)
    assets = load_assets()
    output = assemble(inputs, assets, profile)

    # Exclusive creation. A failed run is left for inspection, never resumed.
    new_child(dest.parent, dest.name).mkdir()
    root_id = direct(folder(dest), True)
    marker = dest / "INCOMPLETE"
    write_new(marker, b"Do not use this copy until verification succeeds.\n")
    new_child(dest, "js").mkdir()
    js_id = direct(dest / "js", True)

    def stable():
        for base, previous in ((dest, root_id), (dest / "js", js_id)):
            require(os.path.samestat(direct(folder(base), True), previous), "Output folder changed.")

    # Expose the main entry point only after the scripts have been read back.
    for name in sorted(output, key=lambda key: (key == "index.html", key)):
        stable()
        write_new(dest / name, output[name])
    stable()
    verify(dest, profile, building=True)
    pinned(source, REQUIRED)
    load_assets()
    stable()
    require(read(marker) == b"Do not use this copy until verification succeeds.\n", "Marker changed.")
    marker.unlink()
    return verify(dest, profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("path", type=Path, help="upstream folder, or built folder with --verify")
    parser.add_argument("destination", type=Path, nargs="?", help="a new folder for the prepared app")
    parser.add_argument("--strict-index", action="store_true", help="require readable shard indices")
    parser.add_argument("--verify", action="store_true", help="check the prepared folder without writing")
    parser.add_argument("--witness-pin", action="store_true",
                        help="with --verify, print only the verified ordinary receipt SHA-256")
    options = parser.parse_args()
    if options.witness_pin and (not options.verify or options.strict_index):
        parser.error("--witness-pin needs --verify and the ordinary profile.")
    if options.verify != (options.destination is None):
        parser.error("Build needs SOURCE DESTINATION. Verification needs --verify DESTINATION.")
    profile = "strict" if options.strict_index else "ordinary"
    try:
        if options.verify:
            verify(options.path, profile)
        else:
            build(options.path, options.destination, profile)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Stopped. {exc}\n")
    if options.witness_pin:
        print(RECEIPT["ordinary"])
        return
    print(f"Verified all nine files for the {profile} profile.")
    print(f"Expected {profile} selection.json SHA-256 {RECEIPT[profile]}")
    if not options.verify:
        print("Open comparison.html in the new folder for the offline sampling example.")
        print("The full app in index.html needs network and WebGPU. Reader V5 assets are excluded.")


if __name__ == "__main__":
    main()

