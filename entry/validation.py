# SPDX-License-Identifier: MIT
"""Post-close ITD1 checks for a trusted local direct job. No reference deck.

Entry authenticates the installed workflow, localstore, build and inputs,
waits for the pair, checks its sidecar and transport receipt and compares
both returned input pins to the original plan before closing the job.
"""
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import subprocess


def _need(ok, reason):
    if not ok:
        raise ValueError("inspection readback refused: " + reason)


def _count(value, cap):
    _need(type(value) is int and 0 <= value <= cap, "count outside limits")
    return value


def _same(actual, expected):
    # JSON comparison distinguishes bool and int even for nested fields.
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False)


def check_readback(record, target, supported, depth_masks):
    """Cross-check equal's entire record against the planned depth domain."""
    _need(type(target) is dict and target.keys() == {"x", "y", "width", "height"},
          "target fields")
    for start, size in (("x", "width"), ("y", "height")):
        length = _count(target[size], 1536)
        _need(length > 0, "empty rectangle")
        _count(target[start], 2147483647 - length)
    sites = target["width"] * target["height"]
    _count(supported, sites)
    _need(type(depth_masks) is list and len(depth_masks) <= 6144, "depth masks")
    possible = 0
    for mask in depth_masks:
        _need(_count(mask, (1 << 17) - 1) > 0, "empty key")
        possible |= mask

    nz = record.get("nonzero") if type(record) is dict else None
    _need(type(nz) is list and len(nz) == 17, "depth counts")
    for depth, count in enumerate(nz):
        _count(count, supported if possible & (1 << depth) else 0)
    # Each supported site contributes to one or more planes. A requested
    # depth may still be entirely zero, including when the store says fill.
    _need(sum(nz) >= supported, "missing support")
    expected = dict(format="ITD1", verified=True, **target, sign=1, shift=0,
                    sites=sites, supported=supported, unsupported=sites-supported,
                    bytes=32+18*sites, raw_offset=32+sites, raw_bytes=17*sites,
                    registration_compared=True, source_compared=False, nonzero=nz)
    _need(_same(record, expected), "equal report")


def _renderer(q, grid, sender, render):
    from native_check import _clocks, _grid

    parent, target = q["parent"], q["target"]
    blocks = _count(len(q["keys"]), 6144)
    _need(parent["step"] == 20, "pitch")
    active, validity_crc = _grid(grid, parent["w"], parent["h"], **target)
    _need(active == q["geometry"], "geometry")
    stored = _count(sender["stored"], blocks)
    payload = stored * 64**3
    facts = dict(ok=True, protocol="IBP1", shape=q["shape"], target=target,
                 step=20, keys=blocks, fills=blocks-stored, cubeBytes=payload)
    _need(_same({k: sender[k] for k in facts}, facts), "sender and plan")
    sites = target["width"] * target["height"]
    supported = _count(render["supported"], active if stored else 0)
    single = _count(render["singleCubeRays"], active)
    boundary = _count(render["boundarySamples"], 17 * (active - single))
    clocks = _clocks(render, "knotsNs blocksNs prepareNs sampleNs sealNs publishNs")
    _need(0 < clocks["totalNs"] < 2**63, "native duration")
    slots = 1 << (max(2, 2*blocks) - 1).bit_length()
    expected = dict(format="ITD1", mode="fused", complete=True, verified=True,
                    backend="direct", **target, sign=1, step=20, shift=0, depth=17,
                    threads=4, sites=sites, active=active, supported=supported,
                    singleCubeRays=single, boundarySamples=boundary, blocks=blocks,
                    stored=stored, zeroBlocks=blocks-stored, blockBytes=payload,
                    arenaBytes=payload, directoryBytes=16*slots, knotBytes=len(grid),
                    outputBytes=32+18*sites, crc32=_count(render["crc32"], 2**32-1),
                    validityCrc32=validity_crc, loadNs=clocks["knotsNs"]+clocks["blocksNs"],
                    **clocks)
    _need(_same(render, expected), "direct renderer")
    return supported


def verify(*, request: Path, grid: Path, deck: Path, equal: Path,
           equal_sha256: str, paired: dict, env: dict, timeout=120) -> dict:
    """Verify the closed artifact. A failure withholds the entire job."""
    import request as desktop
    from contract import digest, parse, pin, read, stamp
    from product import check_deck

    paths = (request, grid, deck, equal)
    _need(len(set(paths)) == 4 and all(p.is_absolute() for p in paths), "paths")
    versions = tuple(map(stamp, paths))
    _need(type(timeout) in (float, int) and isfinite(timeout) and timeout > 0, "timeout")
    _need(paired["ok"] is True, "pair status")
    sender, render = paired["producer"], paired["renderer"]
    request_sha = sender["requestSha256"]
    q = desktop.parse(read(request, desktop.MAX_BYTES), request_sha)
    packed = read(grid, 64 + 24 * 79**2)
    supported = _renderer(q, packed, sender, render)
    _need(versions[2][2] == render["outputBytes"], "deck size")
    _need(pin(equal_sha256) and digest(equal, 64 << 20) == equal_sha256, "reader identity")
    target = q["target"]
    args = [str(equal), str(deck), "--expect",
            *(str(target[k]) for k in ("width", "height", "x", "y")),
            "1", "0", "--supported", str(supported)]
    child = subprocess.run(args, cwd=deck.parent, stdin=subprocess.DEVNULL,
                           env={k: env[k] for k in ("PATH", "LC_ALL") if k in env},
                           capture_output=True, timeout=timeout, close_fds=True)
    line = child.stdout
    _need(child.returncode == 0 and not child.stderr and 0 < len(line) <= 8192
          and line.endswith(b"\n") and line.count(b"\n") == 1 and b"\r" not in line,
          "reader termination or output")
    readback = parse(line)
    check_readback(readback, target, supported, q["depthMask"])
    # Independent Python pass checks CRC, binary support at every site and
    # all plane counts. It does not reconstruct intensities from source CT.
    product = check_deck(deck, target, supported,
                         native=dict(render=render, readback=readback))
    _need(_same(product, paired["product"]), "closed product")
    _need(tuple(map(stamp, paths)) == versions, "changed inputs or product")
    return dict(product=product, readback=readback, requestSha256=request_sha,
                gridSha256=sha256(packed).hexdigest())
