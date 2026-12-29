# SPDX-License-Identifier: MIT
"""Job-scoped change detection for trusted, stationary local Linux inputs.

The caller pins the programs before importing them. Source and registration
digests authenticate supplied identities. Selected outer shards are checked
by file identity and index readback only. No second pass over cube bodies,
freshness assertion, or defence against a hostile filesystem is implied.
"""

from hashlib import sha256
from pathlib import Path
import stat


def _keys(keys, shape):
    """Freeze the parsed request, rejecting aliases before any shard lookup."""
    if type(keys) not in (list, tuple) or len(keys) > 6144:
        raise ValueError("invalid key count")
    result = []
    for row in keys:
        if (type(row) not in (list, tuple) or len(row) != 3
                or any(type(i) is not int or not 0 <= 64*i < n
                       for i, n in zip(row, shape, strict=True))):
            raise ValueError("invalid block address")
        key = tuple(row)
        if result and key <= result[-1]:
            raise ValueError("unordered block request")
        result.append(key)
    return tuple(result)


def _root(p, directory=True):
    info = p.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not (expected(info.st_mode) and info.st_ino and p.resolve(strict=True) == p):
        raise ValueError("unexpected local path")
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class Station:
    """Open before planning. Bind each checked artifact before its first use.

    select() must precede the producer. check() only inspects file metadata.
    finish() rechecks pins and the selected tail indexes before final acceptance.
    Discard the job after any exception. This object never publishes a product.
    """

    def __init__(self, admission, *, sources=None):
        import contract as c

        self._c = c
        self._a = admission
        self._files = {}
        self._selected = None
        self._closed = False
        self._roots = self._identity()
        start = c.stamp(admission.job)
        raw = c.read(admission.job, 65536)
        c.require(c.pin(admission.job_sha) and sha256(raw).hexdigest() == admission.job_sha)
        self._doc = c.parse(raw)
        c.require(c.encode(self._doc) == c.encode(admission.doc)
                  and c.registration(self._doc) == (admission.mesh, admission.group))
        self._files[admission.job] = (start, admission.job_sha, 65536)
        if sources is not None:
            for p, expected in sources.items():
                self.bind(p, expected, 1 << 20)
        self._inputs = c.inputs(self._doc, admission.mesh, admission.group, admission.core)
        self.check()

    def _identity(self):
        a = self._a
        return (_root(a.node, False), _root(a.mesh), _root(a.group), _root(a.group / "0"))

    def bind(self, path, sha, cap):
        """Add one absolute source, verified executable, request or derived file."""
        c = self._c
        c.require(not self._closed and c.pin(sha) and type(cap) is int and cap > 0)
        p = Path(path)
        c.require(c.path(str(path)) == p)
        before = c.stamp(p)
        if p in self._files:
            c.require(self._files[p][:2] == (before, sha))
        c.require(c.digest(p, cap) == sha and c.stamp(p) == before)
        self._files[p] = (before, sha, cap)

    def select(self, keys):
        """Snapshot just the requested outer shard files, in encounter order."""
        from blocks.index import TAIL
        from index_check import locations, snapshot

        self.check()
        self._c.require(self._selected is None)
        self._keys = _keys(keys, self._doc["shape"])
        self._selected = locations(self._a.group, self._keys)
        self._versions = snapshot(self._selected)
        self._c.require(all(TAIL <= v[2] < 2**53 for v in self._versions.values()))

    def check(self):
        from index_check import snapshot

        c, a = self._c, self._a
        c.require(not self._closed and self._identity() == self._roots
                  and c.encode(self._doc) == c.encode(a.doc))
        originals = (a.core, *(a.mesh / name for name in c.LEAVES),
                     a.group / "zarr.json", a.group / "0/zarr.json")
        c.require(tuple(map(c.stamp, originals)) == self._inputs)
        c.require(all(c.stamp(p) == v for p, (v, _, _) in self._files.items()))
        if self._selected is not None:
            c.require(snapshot(self._selected) == self._versions)

    def finish(self, sender):
        """Compare list identity and contiguous body accounting to trusted indexes."""
        from blocks.index import TAIL
        from index_check import verify_indexes

        c, a = self._c, self._a
        self.check()
        c.require(self._selected is not None and type(sender) is dict
                  and c.pin(sender["listSha256"])
                  and all(type(sender[k]) is int and sender[k] >= 0
                          for k in ("shards", "bodyBytes", "bodyReads"))
                  and sender["bodyBytes"] <= 3 << 30)
        index_sha = verify_indexes(self._selected, self._versions, self._keys, sender,
                                   self._doc["group"]["codec"] == "raw")
        c.require(c.inputs(self._doc, a.mesh, a.group, a.core) == self._inputs)
        for p, (_, expected, cap) in self._files.items():
            c.require(c.digest(p, cap) == expected)
        self.check()
        self._closed = True
        return dict(indexSha256=index_sha, indexReadbackBytes=TAIL * len(self._selected),
                    shards=len(self._selected))
