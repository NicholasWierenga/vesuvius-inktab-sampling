# Read four checked direct tiles as one cutout

Use this Python API after four independently accepted InkTab **49f2022 direct** jobs. It reads local files without launching an application or writing a merged raster. Admission scans each deck and compares all six intersections before any lazy reads. Every shared byte must agree. One tile then supplies each pixel.

## Package

Keep these ten files together under `directmosaic/` for `open_planned`.

```text
__init__.py   mosaic.py   deck.py    indexed.py   layers.py
planlink.py   provenance.py   seams.py   spatial.py   terminal.py
```

Put the trusted directory **containing** `directmosaic/` on the import path of a fresh CPython 3.12 process. With `-I -B -S`, have the trusted caller insert that absolute directory at `sys.path[0]` before importing. Avoid flat imports such as `import mosaic` that can resolve unrelated modules.

The example needs only the standard library and these files. The planner and runner need not be installed on the reader's machine. Keep `indexed.py` and `layers.py` even without NumPy. Plan checking loads `planlink.py` on demand. The alternative `open_mosaic` API delegates terminal checks to the issuer and reports `terminalBound=False`.

## Inputs to retain

- Supply canonical `inktab-plan-v1` bytes and their independently approved lowercase SHA-256. The plan fixes step 20, sign +1, shift 0, 17 depths and two-pixel overlaps. Either all four packet hashes were declared beforehand or none were.
- Pass two Python dictionaries keyed by the four exact `jobSha256` strings from the plan. `replies` maps each job to its original `entry/run.py` stdout bytes including the final LF. `pins` maps it to the separately approved lowercase SHA-256 of **that stdout**. Checker output, wrapper summaries and record digests serve different purposes.
- `jobs` and `roots` are lists or tuples in NW, NE, SW, SE order. Use absolute physical paths to the four job JSON files and their four delivery directories. Each directory contains `verified.json` and `result/inspection/deck.itd`. Keep these single-link files and their directories stationary, without symlinks.

Pass the supervisor's decision for **this exact set** as `accepted`. The reader requires the literal boolean `True` for `clean_closure`. For each tile, match the original request SHA-256, plan SHA-256, CT snapshot SHA-256, tile name and job SHA-256 to the independently retained runner and checker captures and their successful exit statuses. Never reuse an approval from another plan, even if all four jobs are byte-identical. A runner reply omits its job ID.

The supervisor must also verify the installation and build, common immutable snapshot and registration, empty diagnostics, complete shutdown and successful pinned saved-result checks. Hashes computed from received files alone cannot establish these facts.

## Read across a join

This API example reads two surface samples across the vertical join and addresses the second by its parent coordinates. In an optional generated example, both samples fall in the center hole and read as zero. Since `point` calls `read_row` internally, agreement demonstrates indexing only. The reader checks all six overlaps separately during admission. The example returns only status after the reader closes. Withhold the entire set on failure.

```python
from directmosaic import open_planned


def check_join(plan, plan_pin, replies, pins, jobs, roots, *, accepted):
    try:
        with open_planned(plan, plan_pin, replies, pins, jobs, roots,
                          clean_closure=accepted) as reader:
            info = reader.describe()
            if not (info["checked"] and info["terminalBound"] and info["plan"]["linked"]):
                return {"checked": False}
            x, y = info["split"]
            with reader.request():
                span = reader.read_row(8, y - reader.y, x - reader.x - 1, 2)
                point = reader.point(x, y)
            if span[1] != point["values"][8]:
                return {"checked": False}
        return {"checked": True, "terminalBound": True, "linked": True}
    except Exception:
        return {"checked": False}
```

Use `reader.point(x, y)` with absolute parent pixels. Row and array indices are local. Plane 8 is the surface, with signed offsets −8 through +8 along the sampled normal. A support byte of 1 means at least one depth is nonzero. The selected depth may still be dark.

For larger reads, `reader.read_into` accepts an exact-size writable buffer. Discard partial reads after any error. With optional NumPy, `reader.arrays()` and `reader.layer_data()` expose lazy views with a default 16 MiB limit per selection. Finish all lazy work inside the context. For eager clients, `reader.plane_data(d=0)` detaches a surface and support pair with an 18 MiB combined default limit. Layer descriptors follow napari conventions. No napari or Qt import is required, and viewer compatibility is untested.
