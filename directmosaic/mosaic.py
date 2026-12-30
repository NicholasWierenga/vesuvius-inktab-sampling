# SPDX-License-Identifier: MIT
"""Read a checked NW, NE, SW, SE delivery as one lazy, stationary ITD1 mosaic."""
from contextlib import contextmanager, ExitStack
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
from threading import RLock

if __package__:
    from . import deck, indexed, layers, provenance, seams, spatial, terminal
else:
    import deck, indexed, layers, provenance, seams, spatial, terminal

__all__ = ["open_mosaic", "open_planned"]
_ORDER = ("TL", "TR", "BL", "BR")
_COMPASS = ("nw", "ne", "sw", "se")
_MAX = 16 << 20


def _need(ok, reason):
    if not ok:
        raise ValueError("ITD1 mosaic: " + reason)


def _absolute(value):
    p = Path(value)
    _need(p.is_absolute() and ".." not in p.parts, "absolute physical paths required")
    return p


class _Metadata:
    """Small authenticated immutable records. Recheck physical identities on use."""

    def __init__(self):
        self._stamps = {}
        self._ids = set()

    def document(self, source, pin):
        # In-memory control records must be immutable and externally bound.
        if type(source) is bytes:
            _need(0 < len(source) <= 65536 and type(pin) is str and
                  sha256(source).hexdigest() == pin, "metadata identity")
            return source
        return self.read(_absolute(source), pin)

    def read(self, path, pin):
        _need(type(pin) is str and len(pin) == 64, "missing pin")
        before = deck._snapshot(path)
        version = before[0]
        length = version[2]
        _need(0 < length <= 65536 and version[:2] not in self._ids, "metadata size or alias")
        fd = os.open(path, deck._FLAGS)
        try:
            held = deck._held(path, before, fd)
            with os.fdopen(fd, "rb", closefd=False) as fh:
                raw = fh.read(length + 1)
            _need(deck._held(path, before, fd) == held, "unstable metadata")
        finally:
            os.close(fd)
        _need(deck._snapshot(path) == before and len(raw) == length and
              sha256(raw).hexdigest() == pin, "metadata identity")
        self._stamps[path] = before
        self._ids.add(version[:2])
        return raw

    def distinct(self, opened):
        identities = {d.identity for d in opened}
        _need(len(identities) == 4 and not identities & self._ids, "aliased inputs")

    def confirm(self):
        for path, stamp in self._stamps.items():
            _need(deck._snapshot(path) == stamp, "metadata changed while open")


@contextmanager
def _guard(tiles):
    # Consistent order across requests. Guard all descriptors on both boundaries.
    with ExitStack() as stack:
        for tile in tiles:
            stack.enter_context(tile.request())
        yield


def _coverage(group, tiles):
    check = spatial.check(group["parent"], group["target"], group["tiles"], split=group["split"])
    _need(check["strictGrid"], "each tile needs an exclusive interior")
    with _guard(tiles):
        actual = seams.verify(tiles)
    for field in ("pairs", "inputSites", "unionSites", "singleSites", "doubleSites",
                  "quadSites", "duplicateSites", "extraCopies", "pairSites", "pairBytes"):
        _need(actual[field] == check[field], "geometry disagrees with seam census")
    return actual


class _Mosaic:
    """A reader remains valid only inside the owning open_mosaic context."""

    def __init__(self, metadata, decks, group, census, plan, terminal_bound):
        self._metadata = metadata
        self._tiles = tuple(decks)
        self._split = tuple(group["split"])
        self._target = group["target"]
        self._depth = 0
        self._closed = False
        self._failed = False
        self._lock = RLock()
        self._report = dict(format="ITD1-mosaic-review-v1", checked=True,
                            profile="direct-49f2022", terminalBound=terminal_bound,
                            sourceManifestSha256=group["runtime"]["sourcesSha256"],
                            preboundPacket=group["preboundPacket"],
                            axes=["signed_depth", "parent_y", "parent_x"],
                            shape=[17, self.height, self.width], depth0=-8,
                            target=self._target, parent=group["parent"],
                            split=list(self._split), coverage=census,
                            supported=census["unionSupported"],
                            manifestSha256=group["manifestSha256"],
                            volumeSha256=group["snapshotSha256"],
                            sourceSha256=group["sourceSha256"],
                            plan=plan, order=list(_COMPASS), sign=1, shift=0)

    @property
    def x(self):
        return self._target["x"]

    @property
    def y(self):
        return self._target["y"]

    @property
    def width(self):
        return self._target["width"]

    @property
    def height(self):
        return self._target["height"]

    @property
    def shape(self):
        return (17, self.height, self.width)

    def _live(self):
        _need(not self._closed and not self._failed, "reader is closed or invalidated")

    def confirm(self):
        with self._lock:
            self._live()
            try:
                self._metadata.confirm()
                for d in self._tiles:
                    d.confirm()
            except Exception:
                self._failed = True
                raise
            return True

    @contextmanager
    def request(self):
        """Keep all four source handles stationary over one bounded read."""
        with self._lock:
            self._live()
            if self._depth:
                yield self
                return
            try:
                self._metadata.confirm()
                with _guard(self._tiles):
                    self._depth = 1
                    try:
                        yield self
                    finally:
                        self._depth = 0
                self._metadata.confirm()
            except (OSError, ValueError, RuntimeError):
                self._failed = True
                raise

    def describe(self):
        self.confirm()
        return deepcopy(self._report)

    def read_row(self, plane, y, x, width):
        """Local half-open row span. Use 0..16 for intensities or None for support."""
        if not (plane is None or type(plane) is int and 0 <= plane < 17):
            raise IndexError("plane must be 0..16 or None for support")
        if not (type(x) is type(y) is type(width) is int and
                0 <= y < self.height and 0 <= x <= self.width and 0 <= width <= self.width-x):
            raise IndexError("row outside mosaic")
        section = 0 if plane is None else plane + 1
        gx, gy = x+self.x, y+self.y
        sx, sy = self._split
        side = 2 if gy >= sy else 0
        left = max(0, min(width, sx-gx))
        with self.request():
            a = self._tiles[side].span(section, gx, gy, left) if left else b""
            b = (self._tiles[side+1].span(section, gx+left, gy, width-left)
                 if left < width else b"")
            _need(len(a) + len(b) == width, "short composite row")
        return a+b

    def point(self, x, y):
        """All 17 bytes in signed order at one absolute parent site."""
        if type(x) is not int or type(y) is not int:
            raise IndexError("integer parent coordinates required")
        i, j = x-self.x, y-self.y
        with self.request():
            mask = self.read_row(None, j, i, 1)[0]
            values = [self.read_row(p, j, i, 1)[0] for p in range(17)]
            _need(mask == int(any(values)), "point support contradiction")
        return dict(x=x, y=y, support=mask, offsets=list(range(-8, 9)), values=values)

    def arrays(self, *, max_bytes=_MAX):
        self.confirm()
        return indexed.arrays(self, max_bytes=max_bytes)

    def layer_data(self, *, max_bytes=_MAX):
        return layers.layer_data(*self.arrays(max_bytes=max_bytes), x=self.x, y=self.y)

    def plane_data(self, *, d, max_bytes=layers.DEFAULT_PLANE_BYTES):
        """Bounded image and support snapshots for eager two-dimensional clients."""
        return layers.plane_data(self, d=d, max_bytes=max_bytes)

    def read_into(self, key, out, *, support=False, max_bytes=_MAX):
        """Read local indices into an exact-size buffer. Discard it on error."""
        return indexed.read_into(self, key, out, support=support, max_bytes=max_bytes)


def _check_counts(verified, tile):
    receipt = provenance._parse(verified, canonical=True)
    provenance._same(receipt["renderer"]["crc32"], tile.crc32, "deck and renderer CRC")
    provenance._same(receipt["readback"]["nonzero"], list(tile.nonzero), "per-plane counts")


@contextmanager
def _open(auth_path, auth_sha256, job_paths, delivery_roots, plan_path, plan_sha256, captures):
    _need(all(isinstance(items, (list, tuple)) and len(items) == 4
              for items in (job_paths, delivery_roots)), "expected four jobs and roots")
    _need((plan_path is None) == (plan_sha256 is None), "plan and its digest are a pair")
    meta = _Metadata()
    auth_bytes = meta.document(auth_path, auth_sha256)
    auth, split = provenance._authority(auth_bytes, auth_sha256)
    with ExitStack() as resources:
        records, decks = [], []
        for name, item, job, folder in zip(_ORDER, auth["tiles"], job_paths,
                                           delivery_roots, strict=True):
            base = _absolute(folder)
            job_data = meta.read(_absolute(job), item["jobSha256"])
            verified = meta.read(base / "verified.json", item["verifiedSha256"])
            tile = resources.enter_context(deck.open_deck(
                base / "result/inspection/deck.itd", item["deckSha256"], target=item["target"]))
            info = dict(sha256=tile.sha256, bytes=tile.size, supported=tile.supported,
                        sign=tile.sign, shift=tile.shift, target=tile.target)
            records.append(dict(id=name, job=job_data, verified=verified, deck=info))
            decks.append(tile)
        group = provenance.admit(auth_bytes, auth_sha256, records)
        _need(group["split"] == split, "inconsistent cut")
        for record, d in zip(records, decks):
            _check_counts(record["verified"], d)
        plan = None
        if plan_path is not None:
            if __package__:
                from . import planlink
            else:
                import planlink
            raw_plan = meta.document(plan_path, plan_sha256)
            plan = planlink.check(raw_plan, plan_sha256, group, records)
        if captures is not None:
            _need(plan is not None and terminal.check_products(auth_bytes, captures, records)
                  is True, "captured products")
        meta.distinct(decks)
        meta.confirm()
        census = _coverage(group, decks)
        reader = _Mosaic(meta, decks, group, census, plan, captures is not None)
        reader.confirm()
        try:
            yield reader
            reader.confirm()
        finally:
            with reader._lock:
                reader._closed = True


def open_mosaic(auth_path, auth_sha256, job_paths, delivery_roots, *,
                plan_path=None, plan_sha256=None):
    """Open with an independently authenticated mosaic-input-v1 authority.

    Supply four absolute job paths and four absolute roots in NW, NE, SW, SE
    order. Authority and optional checked plan may be paths or immutable
    bytes. Use a digest obtained independently of the files being received.
    This route delegates validation of all four terminal captures to the issuer.
    """
    return _open(auth_path, auth_sha256, job_paths, delivery_roots,
                 plan_path, plan_sha256, None)


def open_planned(plan_bytes, plan_sha256, stdout_by_job, approved_stdout_sha_by_job,
                 job_paths, delivery_roots, *, clean_closure):
    """Join a checked directtiler plan to four approved entry stdout records.

    Each mapping uses the four exact job hashes, with immutable bytes for the
    original captures and lowercase digests from the independent controller.
    clean_closure attests external plan, installation, build, volume, checker
    and process acceptance. A successful read never establishes those facts.
    """
    _need(type(stdout_by_job) is type(approved_stdout_sha_by_job) is dict and
          len(stdout_by_job) == len(approved_stdout_sha_by_job) == 4, "four captures")
    saved = stdout_by_job.copy()
    auth = terminal.authority(plan_bytes, plan_sha256, saved,
                              approved_stdout_sha_by_job.copy(), clean_closure=clean_closure)
    return _open(auth, sha256(auth).hexdigest(), job_paths, delivery_roots,
                 plan_bytes, plan_sha256, saved)
