# SPDX-License-Identifier: MIT
"""Reopen a stationary direct result in the same trusted checkout.

Use only after clean entry exit, empty stderr and full process shutdown.
This checks files against saved stdout. It cannot recover the exit status,
authenticate an untrusted capture, or prove the contents of a source store.
"""
from hashlib import sha256
import os
from pathlib import Path
import sys
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
RUNTIME_SHA256 = "49355ae864c37c64c42b3fd5a3213c0f6f83e0d37a7ec31c6f5a2116e2772134"
FILES = ("verified.json", "plan/request/request.json", "plan/mesh-request.json",
         "plan/grid.sk20", "pair/producer.json", "result/inspection/deck.itd")


def _inventory(out, stamp):
    # Refuse unexpected names immediately. Never walk an arbitrary subtree.
    for folder, names in (
        ("", {"verified.json", "plan", "pair", "result"}),
        ("plan", {"request", "mesh-request.json", "grid.sk20"}),
        ("plan/request", {"request.json"}), ("pair", {"producer.json"}),
        ("result", {"inspection"}), ("result/inspection", {"deck.itd"}),
    ):
        path = out / folder
        if path.resolve(strict=True) != path:
            raise ValueError("indirect directory")
        with os.scandir(path) as members:
            for member in members:
                names.remove(member.name)
        if names:
            raise ValueError("missing output")
    return tuple(stamp(out / name) for name in FILES)


def check(job_name, job_sha, capture_name, out_name):
    import roster
    sources = roster.snapshot(ROOT)
    import contract as c
    import receipt
    import registration
    import request
    import validation
    from native_check import _clocks
    from product import check_deck

    manifest = ROOT / "stream/SOURCES.json"
    source_id = c.stamp(manifest)
    source_map = {p.relative_to(ROOT).as_posix(): pin for p, pin in sources.items()}
    source_bytes = c.encode(source_map)
    c.require(len(source_map) == 89 and source_bytes == c.read(manifest, 65536)
              and sha256(source_bytes).hexdigest() == RUNTIME_SHA256)
    job, capture, out = map(c.path, (job_name, capture_name, out_name))
    c.require(job != capture and not any(p.is_relative_to(out) for p in (job, capture)))

    def state():
        return c.stamp(job), c.stamp(capture), _inventory(out, c.stamp)

    before = state()
    raw = c.read(job, 65536)
    c.require(sha256(raw).hexdigest() == job_sha)
    doc = c.parse(raw)
    box = registration.native_box(doc)
    sites = box[-2] * box[-1]
    c.require(doc["format"] == "local-inspect-v1" and c.pin(doc["buildSha256"]))
    c.require(doc.keys() == set(("format mode meshPath meshSha256 groupPath group step sign "
                                 "shift shape target buildSha256 packetSha256").split()))
    c.require(doc["meshSha256"].keys() == set(c.LEAVES)
              and all(c.pin(v) for v in doc["meshSha256"].values()))
    group = doc["group"]
    c.require(group.keys() == {"name", "groupSha256", "arraySha256", "codec"}
              and group["name"] == Path(doc["groupPath"]).name)
    final, req, mesh, grid, side, deck = (out / name for name in FILES)
    data = c.read(final, 65536)
    record = c.parse(data)
    paired = record["pair"]
    body = c.read(req, request.MAX_BYTES)
    req_sha = sha256(body).hexdigest()
    q = request.parse(body, req_sha)
    plan = dict(request=q, requestSha256=req_sha)
    sender = receipt.validate_pair(SimpleNamespace(doc=doc, sites=sites), plan, paired,
                                   c.read(side, 65536))
    parent, target = q["parent"], q["target"]
    w, h = parent["w"], parent["h"]
    instruction = c.encode(dict(kind="mesh", w=w, h=h, step=20, sign=1,
                                sha256=doc["meshSha256"], **target))
    c.require(c.read(mesh, 16384) == instruction and 12*w*h <= 96 << 20)
    mesh_sha = sha256(instruction).hexdigest()
    packed = c.read(grid, 64 + 24*79**2)
    grid_sha = sha256(packed).hexdigest()
    render, rb = paired["renderer"], record["readback"]
    supported = validation._renderer(q, packed, sender, render)
    validation.check_readback(rb, target, supported, q["depthMask"])
    product = check_deck(deck, target, supported, native=dict(render=render, readback=rb))
    c.require(c.encode(product) == c.encode(paired["product"]))

    # Rebuild the canonical receipt from the checked components. Clocks and
    # source length are reported quantities, not measured by this reader.
    pack = record["pack"]
    clocks = _clocks(pack, "registrationAndCoreNs readAndDecodeNs sheetAndPackNs hashWriteCloseNs")
    length = pack["sourceBytes"]
    c.require(type(length) is int and 0 < length <= 96 << 20 and clocks["totalNs"] < 2**53)
    expected = dict(
        format="local-inspect-stream-v1", complete=True, mode="direct", jobSha256=job_sha,
        sourcesSha256=RUNTIME_SHA256, coreSha256=c.CORE,
        buildSha256=doc["buildSha256"], requestSha256=req_sha,
        meshRequestSha256=mesh_sha, gridSha256=grid_sha, preboundPacket=paired["preboundPacket"],
        parent=parent, knotSha256=q["knotSha256"], raysSha256=q["raysSha256"],
        plan=dict(ok=True, mode="plan", keys=len(q["keys"]), sites=sites,
                  geometry=q["geometry"], bytes=len(body)),
        pack=dict(mode="pack", format="SK20", fullSource=True, step=20, sign=1, **target,
                  sourceBytes=length, xyzBytes=12*w*h, bytes=len(packed), sha256=grid_sha,
                  requestSha256=mesh_sha, **clocks),
        producer=sender, renderer=render, wire=paired["wire"], pair=paired, readback=rb,
        product=product, indexSha256=paired["indexSha256"],
        indexReadbackBytes=paired["indexReadbackBytes"], shards=sender["shards"])
    c.require(data == c.encode(expected))
    facts = dict(deckSha256=product["sha256"], bytes=product["bytes"], supported=supported)
    reply = dict(complete=True, mode="direct", verifiedSha256=sha256(data).hexdigest(), **facts)
    c.require(c.read(capture, 8192) == c.encode(reply) and state() == before)
    c.require(c.stamp(manifest) == source_id and roster.snapshot(ROOT) == sources)
    return c.encode(dict(checked=True, **facts))


if __name__ == "__main__":
    if not (len(sys.argv) == 5 and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 12) and sys.platform == "linux"
            and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and sys.byteorder == "little" and not sys.flags.optimize):
        sys.exit("Usage: python3.12 -I -B -S check_result.py JOB JOB_SHA256 STDOUT NEW_DIR")
    sys.path[:0] = [str(ROOT / name) for name in ("entry", "workflow", "localstore")]
    try:
        sys.stdout.buffer.write(check(*sys.argv[1:]))
        sys.stdout.buffer.flush()
    except Exception:
        sys.exit("Result check failed. Withhold this directory.")
