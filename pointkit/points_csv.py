# SPDX-License-Identifier: MIT
"""Local 3-D landmarks for napari's built-in Points CSV reader.

Use an untransformed, full level-zero ZYX array in the same registration.
The axes follow column order. Extra fields are per-point properties. The reader
drops the leading index, so authenticate the original CSV bytes separately.
The optional readback accepts csv_to_layer_data(str(path), require_type="points")
from napari_builtins.io (0.6.6 or 0.10.1). No viewer import or launch here.
https://github.com/napari/napari/blob/v0.10.1/src/napari_builtins/io/_read.py#L291-L325
https://github.com/napari/napari/blob/v0.10.1/src/napari_builtins/io/_write.py#L184-L226
"""
import csv
from hashlib import sha256
import io
import re


HEADER = ("index", "axis-0", "axis-1", "axis-2", "parent_x", "parent_y",
          "signed_depth", "step_x", "step_y", "step_z", "donor_blocks",
          "receipt_id", "deck_id", "job_id", "request_id", "grid_id")


def _records(rows, ids):
    if (type(rows) not in (tuple, list) or not 1 <= len(rows) <= 4096
            or type(ids) not in (tuple, list) or len(ids) != 5
            or not all(type(s) is str and re.fullmatch("[0-9a-f]{64}", s) for s in ids)):
        raise ValueError("invalid point count or identity")
    tags = tuple(k + "_" + s for k, s in zip("vdjqg", ids, strict=True))
    for row in rows:
        if type(row) not in (tuple, list) or len(row) != 10:
            raise ValueError("expected one complete landmark")
        z, y, x, u, v, depth, dx, dy, dz, blocks = row
        if not (all(type(a) in (int, float) and 0 <= a <= 262143 for a in (z, y, x))
                and all(type(a) is int and 0 <= a <= 20 * 1048575 for a in (u, v))
                and type(depth) is int and -8 <= depth <= 8
                and all(type(a) in (int, float) and -1 <= a <= 1 for a in (dx, dy, dz))
                and any((dx, dy, dz)) and type(blocks) is int and blocks in (1, 2, 4, 8)):
            raise ValueError("invalid landmark")
        # Float tokens retain fractional steps and signed zero under type inference.
        yield (float(z), float(y), float(x), u, v, depth,
               float(dx), float(dy), float(dz), blocks, *tags)


def encode(rows, ids):
    """Encode checked ZYX, parent XY, depth, step XYZ and donor count, in pick order.

    ids holds the verified receipt, deck, job, request and grid SHA-256s in order.
    """
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows((i, *row) for i, row in enumerate(_records(rows, ids)))
    return out.getvalue().encode("ascii")


def verify_layer(layer, rows, ids):
    """Check all returned positions and properties against independently trusted rows."""
    try:
        data, metadata, kind = layer
        props = metadata["properties"]
        if (kind != "points" or data.shape != (len(rows), 3)
                or set(metadata) != {"properties"} or set(props) != set(HEADER[4:])):
            raise ValueError("unexpected Points schema")
        columns = (props[name].tolist() for name in HEADER[4:])
        actual = zip(data.tolist(), *columns, strict=True)
        for (position, *fields), expected in zip(actual, _records(rows, ids), strict=True):
            # Compare round-trip representations to distinguish signed zeros and types.
            values = (*position, *fields)
            if any(type(a) is not type(b) or repr(a) != repr(b)
                   for a, b in zip(values, expected, strict=True)):
                raise ValueError("changed point or property")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("napari Points readback mismatch") from exc
    return True


def verify_csv(raw: bytes, expected_sha: str, layer):
    """Check this generator's exact CSV and a trusted built-in reader's tuple.

    Authenticate expected_sha independently. For other numeric spellings use
    verify_layer with the original rows. This check cannot establish provenance.
    """
    if (type(raw) is not bytes or not 0 < len(raw) <= 2 << 20
            or type(expected_sha) is not str or len(expected_sha) != 64
            or sha256(raw).hexdigest() != expected_sha):
        raise ValueError("CSV length or identity mismatch")
    if not raw.isascii() or not raw.endswith(b"\n") or not 2 <= raw.count(b"\n") <= 4097:
        raise ValueError("unexpected CSV record count")
    head, *lines = raw[:-1].decode("ascii").split("\n")
    if head != ",".join(HEADER):
        raise ValueError("unexpected CSV header")

    # Only numeric fields and five tagged digests are emitted. No quoted values.
    rows, ids = [], None
    for line in lines:
        if len(line) > 512 or line.count(",") != 15:
            raise ValueError("unexpected CSV row")
        fields = line.split(",")
        if ids is None:
            ids = tuple(value[2:] for value in fields[11:])
        try:
            rows.append((*map(float, fields[1:4]), *map(int, fields[4:7]),
                         *map(float, fields[7:10]), int(fields[10])))
        except ValueError:
            raise ValueError("invalid CSV number") from None
    # Reconstruct even the discarded index, every prefix and all repeated IDs.
    if encode(rows, ids) != raw:
        raise ValueError("noncanonical point CSV")
    return verify_layer(layer, rows, ids)
