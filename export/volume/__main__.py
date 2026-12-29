"""Prepare local uint8 NPY blocks with python -B -m volume."""

import argparse

from . import prepare


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -B -m volume", allow_abbrev=False,
                                     description="Prepare aligned blocks from a local uint8 ZYX array.")
    parser.add_argument("volume", metavar="SOURCE_NPY", help="absolute path to a stationary .npy file")
    parser.add_argument("destination", metavar="ABSENT_DEST", help="absolute path to a new directory")
    parser.add_argument("--name", required=True, help="original volume name")
    axes = ("Z", "Y", "X")
    parser.add_argument("--start", required=True, nargs=3, type=int, metavar=axes, help="inclusive voxel")
    parser.add_argument("--stop", required=True, nargs=3, type=int, metavar=axes, help="exclusive bound")
    parser.add_argument("--voxel-size-zyx", required=True, nargs=3, type=float, metavar=axes,
                        help="native voxel spacing in micrometres")
    parser.add_argument("--max-blocks", type=int, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.volume.lower().endswith(".npy"):
        parser.error("SOURCE_NPY must end in .npy")
    try:
        prepare(**vars(args))
    except (OSError, ValueError, TypeError, OverflowError, MemoryError) as exc:
        parser.exit(1, f"{type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
