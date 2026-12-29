# SPDX-License-Identifier: MIT
"""One local IBP1 producer. Usage: run.py JOB JOB_SHA REQUEST REQUEST_SHA PRODUCER_JSON."""
import os
from pathlib import Path
import stat
import sys


_PART = ".producer.json.part"


def _publish(path, original_parent, data):
    """Publish a closed receipt without replacing an existing file."""
    parent = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(os.fstat(parent), original_parent):
            raise ValueError("receipt parent changed")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(_PART, flags, 0o600, dir_fd=parent)
        try:
            try:
                if os.write(fd, data) != len(data):
                    raise OSError("short receipt write")
                os.fsync(fd)
            finally:
                os.close(fd)
            os.link(_PART, path.name, src_dir_fd=parent, dst_dir_fd=parent,
                    follow_symlinks=False)
        finally:
            os.unlink(_PART, dir_fd=parent)
    finally:
        os.close(parent)


def main():
    # Only the private duplicate carries binary data. Any unexpected library
    # output goes to diagnostics, which the controller requires to be empty.
    pipe = os.fstat(1)
    if os.path.samestat(pipe, os.fstat(2)):
        raise SystemExit(1)
    fd = os.dup(1)
    try:
        os.dup2(2, 1, inheritable=False)
        if not (stat.S_ISFIFO(pipe.st_mode) and os.get_blocking(fd)
                and sys.platform == "linux" and sys.byteorder == "little"
                and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
                and sys.flags.isolated and sys.flags.dont_write_bytecode
                and not sys.flags.optimize and len(sys.argv) == 6):
            raise ValueError("expected isolated Linux producer and a blocking pipe")

        root = Path(__file__).resolve(strict=True).parent.parent
        roots = (root, root / "producer", root / "workflow", root / "localstore")
        # A checkout-level prepare.py may exist. Prefer localstore, workflow,
        # then the producer helpers. ROOT supplies the producer package.
        sys.path[:0] = [str(p) for p in reversed(roots)]
        import producer
        if Path(producer.__file__) != roots[1] / "__init__.py":
            raise ImportError("unexpected producer package")
        import contract
        from producer.registration import admit_job
        from producer.sender import send_plan

        job, job_pin, request, request_pin, result = sys.argv[1:]
        dest = contract.path(result, new=True)
        contract.require(dest.name == "producer.json")
        contract.path(str(dest.with_name(_PART)), new=True)
        original_parent = dest.parent.lstat()

        doc, options = admit_job(job=job, job_pin=job_pin, request=request,
                                 request_pin=request_pin)
        contract.require(sys.flags.no_site or doc["group"]["codec"] == "vc-delta3d")
        contract.require(not any(dest.is_relative_to(p)
                                 for p in (doc["meshPath"], options["group"], *roots[1:])))

        with open(fd, "wb", buffering=0, closefd=False) as out:
            receipt = send_plan(out, **options)
    finally:
        os.close(fd)

    contract.require(options["confirm"](final=True) is None)
    data = contract.encode(receipt)
    _publish(dest, original_parent, data)
    contract.require(contract.read(dest, len(data)) == data)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("IBP1 producer refused. Withhold all output.") from None
