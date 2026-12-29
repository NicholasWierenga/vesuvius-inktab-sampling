"""Build only the private, exact InkTab source needed by this export kit."""
import argparse
import hashlib
from pathlib import Path
import stat
import sys

PREPARE = "908fcf518c7a304fed2d7dded77af43f095202a63a6f0c9b3d64b1e31760f71c"
PLANNER = "25fea8482db1e0fce23b16cc379c368dee32d10188f1bace340e8c3250d4c448"
PLANNER_LICENSE = "ec5bbe939a0454806bd99b0a7a7fba3aa749f93baf69d268060741c52c92a03c"
ORIGINAL = "43a002be3e55c0f576d6d1be092b350d3ad9562363f896c4384cf2322d9b9fed"
INKTAB_LICENSE = "091eb8d159383089109339863ba0e6870bfd29c83de13b9d4d9dd36d8dd2f54d"
PREPARED = "b71011f6251007a5f0559a40206650285974684e5e6ce1a79a90d06ebd9f41af"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def directory(path):
    require(path.is_absolute() and path.resolve(strict=True) == path and
            path.is_dir() and not path.is_symlink(), "Use existing direct absolute directories.")
    return path


def read(path, pin):
    directory(path.parent)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            path.resolve(strict=True) == path and 0 < info.st_size <= 2**20,
            f"Expected a small regular file for {path.name}.")
    with path.open("rb") as stream:
        data = stream.read(2**20 + 1)
    require(len(data) == info.st_size and hashlib.sha256(data).hexdigest() == pin,
            f"Unsupported {path.name}. Check the source revision and LF line endings.")
    return data


def build(checkout, out):
    here = directory(Path(__file__).parent)
    require(here.name == "export", "Keep build_source.py in the repository's export folder.")
    repo = here.parent
    directory(checkout)
    directory(out.parent)
    core_path = str(out / "js" / "core.js")
    require(len(core_path) <= 4096 and not any(c in core_path for c in "\r\n*,?"),
            "Use a short output path without newlines, wildcards or commas.")
    require(out.name not in ("", ".", "..") and not out.exists() and not out.is_symlink(),
            "Choose a new destination under an existing parent.")
    for root in (checkout, repo):
        require(root != out and root not in out.parents,
                "Keep the destination outside both source trees.")

    core = read(checkout / "js" / "core.js", ORIGINAL)
    upstream_notice = read(checkout / "LICENSE", INKTAB_LICENSE)
    local_notice = read(repo / "LICENSE", PLANNER_LICENSE)
    planner = read(repo / "planner.mjs", PLANNER)
    helper = repo / "prepare.py"
    code = read(helper, PREPARE)
    # Execute the checked repository bytes in isolation from imports of local files.
    # Do not enter the helper CLI or run any checkout code.
    scope = {"__name__": "_exact_export", "__file__": str(helper)}
    exec(compile(code, str(helper), "exec"), scope)
    result = scope["integrate"](core, planner, strict_index=False)
    require(len(result) == 45632 and hashlib.sha256(result).hexdigest() == PREPARED,
            "Unexpected prepared source. No output was created.")

    out.mkdir(mode=0o700)
    (out / "js").mkdir(mode=0o700)
    for file, data, pin in ((out / "LICENSE", upstream_notice, INKTAB_LICENSE),
                            (out / "PLANNER-LICENSE.txt", local_notice, PLANNER_LICENSE),
                            (out / "js" / "core.js", result, PREPARED)):
        with file.open("xb") as stream:
            require(stream.write(data) == len(data), "Short output write.")
        require(read(file, pin) == data, "Output readback failed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
        usage="python3.12 -I -B %(prog)s CHECKOUT DESTINATION")
    parser.add_argument("checkout", type=Path, help="Absolute original InkTab directory")
    parser.add_argument("destination", type=Path, help="Fresh absolute private directory")
    args = parser.parse_args()
    try:
        require(sys.flags.isolated and sys.dont_write_bytecode, "Use python3.12 -I -B.")
        build(args.checkout, args.destination)
    except OSError as exc:
        parser.error(f"File operation failed ({exc.strerror}). Keep any partial folder unused.")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Verified js/core.js (45632 bytes, SHA-256 {PREPARED})")


if __name__ == "__main__":
    main()
