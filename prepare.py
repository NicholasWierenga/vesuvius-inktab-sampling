"""Prepare a separate InkTab checkout with exact trilinear source selection."""
import argparse
import hashlib
import json
from pathlib import Path

COMMIT = "3d55d7247aa55248738a15c35e01be9cd0f0383a"
REQUIRED = {
    "index.html": "2867c86b5a80e56edba69200e1a6c13565b3b538bf6408e9787af316df61f62b",
    "LICENSE": "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d",
    "js/app.js": "4a68ae4be5f735c68ae39c3fc96460c5db4688132870ac8420e7808796d34ccd",
    "js/core.js": "43a002be3e55c0f576d6d1be092b350d3ad9562363f896c4384cf2322d9b9fed",
    "js/reader-v5.js": "43abba91ce1d8fbacd2557db422d884f0a6793c35364db4a947fc57a6d83f842"
}
HERE = Path(__file__).resolve().parent
PLANNER = {
    "exact": [
        "planner.mjs",
        "25fea8482db1e0fce23b16cc379c368dee32d10188f1bace340e8c3250d4c448"
    ],
    "direct": [
        "reference.mjs",
        "c2475a7ad32d3f6c4f46cef61b6c9bff36ab211c9ff980289112c9ddb4d3302e"
    ]
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(root, name, pin):
    file = root / name
    if file.resolve(strict=True) != file or not file.is_file() or file.stat().st_size > 2**20:
        raise ValueError(f"Expected a small ordinary file at {name}.")
    body = file.read_bytes().replace(b"\r\n", b"\n")
    if digest(body) != pin:
        raise ValueError(f"Unsupported {name}. Use the documented source revision.")
    return body


def integrate(core, source, strict_index=False):
    """Change source selection and check each address against the logical grid."""
    lines = core.splitlines(keepends=True)
    if digest(core) != REQUIRED["js/core.js"] or len(lines) != 514:
        raise ValueError("The core revision changed.")
    entry = source.decode("utf-8")
    if entry.count("export function planChunks(") != 1:
        raise ValueError("Unexpected planner entry.")
    body = entry.replace("export function planChunks(", "function planChunks(")
    # Keep the application a classic script. Local file use needs no module server.
    wrapped = ("\nconst planTileSources = (() => {\n" + body +
               "\nreturn planChunks;\n})();\n").encode("utf-8")
    planning = b"""    const plan = planTileSources({pt, mask, S, D, shift, shape: V.shape});
    await Promise.all(Array.from(plan.keys, async ([id, address]) => {
      const block = await V.chunk(...address);
      if (block !== null && (!(block instanceof Uint8Array) || block.length !== 262144)) {
        throw new Error("Expected a 64-cubed CT block or an explicit empty block");
      }
      need.set(id, block);
    }));
"""
    addressing = b"""    const [depth, height, width] = V.shape;
    const at = (z, y, x) => {
      if (z < 0 || z >= depth || y < 0 || y >= height || x < 0 || x >= width) return 0;
      const id = key(z >> 6, y >> 6, x >> 6);
      if (lk !== id) {
        lc = need.get(id);
        lk = id;
      }
      return lc ? lc[(z % 64) * 4096 + (y % 64) * 64 + (x % 64)] : 0;
    };
"""
    missing = b'      if (!b) throw new Error("No bytes for a listed CT block");\n'
    if strict_index:
        helper = checked(HERE, "strict-index.js", "2a0def7cf5d6af432d1c5f8b81247b7c615dc615efa105c421acd5192d8b7362")
        fixes = json.loads(checked(HERE, "SPLICES.json", "183b3e50c2a9c8b41c49ad7d2461d264d69d21fd5afebccfde455e54e9a6a85e"))
        if fixes["stock_sha256"] != digest(core) or fixes["line_count"] != len(lines):
            raise ValueError("The strict source revision changed.")
        # Apply the source guards against one-based positions in the pinned input.
        insert = lambda name: fixes[name].encode("utf-8")
        offset = planning.index(b"\n") + 1
        planning = planning[:offset] + insert("after_d94_plan") + planning[offset:]
        lines[24] += insert("after_25")
        lines[98] += insert("after_99")
        for first, last in ((77, 83), (104, 107), (126, 126), (129, 136), (138, 138)):
            label = str(first) if first == last else f"{first}_{last}"
            lines[first-1] = insert("replace_" + label)
            for idx in range(first, last):
                lines[idx] = b""
        wrapped += helper
        missing = b""
    return b"".join(lines[:4] + [wrapped] + lines[4:135] + [missing] +
                    lines[135:194] + [planning] + lines[201:202] +
                    [addressing] + lines[203:])


# Optional support files already present in a full upstream checkout.
# Git blob IDs here identify files in the public revision.
SIDECARS = {
    "v5/LICENSE": (1071, "708eeabee49b00bed41279e5a8347240f538f9ef"),
    "v5/graph.bin": (111330, "96f68b6bc0a65e9e02b314bb05fa154c1eb24f8d"),
    "v5/slots.json": (34286, "718aaf2818c4954a64204fcabddacc28393d64fb"),
}


def sidecars(root):
    folder = root / "v5"
    if not folder.exists() and not folder.is_symlink():
        return {}
    found = {}
    for name, (size, blob) in SIDECARS.items():
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 2 * size:
            raise ValueError(f"Invalid optional file at {name}.")
        data = path.read_bytes()
        if not name.endswith(".bin"):
            data = data.replace(b"\r\n", b"\n")
        header = f"blob {len(data)}\0".encode("ascii")
        if len(data) != size or hashlib.sha1(header + data, usedforsecurity=False).hexdigest() != blob:
            raise ValueError(f"Optional file {name} differs from the upstream Git revision.")
        found[name] = data
    return found


def build(source, destination, planner, strict_index=False):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Choose a new, empty destination name.")
    root = source.resolve(strict=True)
    where = destination.parent.resolve(strict=True) / destination.name
    if where == root or root in where.parents or HERE in where.parents:
        raise ValueError("Keep the derived checkout separate from both source folders.")
    inputs = {name: checked(root, name, sha) for name, sha in REQUIRED.items()}
    module, pin = PLANNER[planner]
    code = checked(HERE, module, pin)
    product = integrate(inputs["js/core.js"], code, strict_index)
    # Keep the original for an offline comparison on generated data.
    outputs = dict(inputs)
    outputs["PLANNER-LICENSE.txt"] = checked(HERE, "LICENSE", "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c")
    attached = sidecars(root)
    outputs.update(attached)
    outputs["js/original.js"] = inputs["js/core.js"]
    outputs["js/core.js"] = product
    outputs["comparison.html"] = checked(HERE, "comparison.html", "76944f7dfe506ee2a75cb72e86a75f7e78166dd246af0babbb06d28eb3a8252f")
    report = {
        "upstream": COMMIT,
        "planner": planner,
        "strict_index": strict_index,
        "reader_v5_sidecars": bool(attached),
        "planner_sha256": pin,
        "normalized_input_sha256": REQUIRED,
        "created_sha256": {k: digest(v) for k, v in outputs.items()},
    }
    where.mkdir()
    mark = where / "INCOMPLETE"
    mark.touch(exist_ok=False)
    (where / "js").mkdir()
    if attached:
        (where / "v5").mkdir()
    for name, data in outputs.items():
        with (where / name).open("xb") as f:
            f.write(data)
        if (where / name).read_bytes() != data:
            raise IOError(f"Readback failed for {name}")
    with (where / "selection.json").open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    recorded = json.loads((where / "selection.json").read_bytes())
    if recorded != report:
        raise IOError("The selection receipt changed.")
    for name, sha in recorded["created_sha256"].items():
        if digest((where / name).read_bytes()) != sha:
            raise IOError(f"Final check failed for {name}")
    mark.unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="An unmodified, supported InkTab folder")
    parser.add_argument("destination", type=Path, help="A new folder next to the unmodified copy")
    parser.add_argument("--planner", choices=PLANNER, default=next(iter(PLANNER)))
    parser.add_argument("--strict-index", action="store_true",
                        help="Stop on unavailable shard indices, even in sparse volumes.")
    args = parser.parse_args()
    try:
        result = build(args.source, args.destination, args.planner, args.strict_index)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Stopped. {exc}\n")
    if not result["reader_v5_sidecars"]:
        print("This source lacks the optional v5 folder. Reader V5 will be unavailable.")
    print("Built a separate InkTab folder. Open comparison.html for the offline check.")
    print(f"Using {result['planner']} selection. The original files are unchanged.")


if __name__ == "__main__":
    main()
