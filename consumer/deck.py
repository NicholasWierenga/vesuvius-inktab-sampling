# SPDX-License-Identifier: MIT
"""Read-only provisional ITD1 verification after both pipe children have exited.

Inputs are the independently parsed desktop request, authenticated grid, measured
Frames facts and strict native stdout object. Source custody and exit checks are
the caller's responsibility. Entry runs equal separately before acceptance.
"""
from hashlib import sha256
from math import isnan
from pathlib import Path
from struct import iter_unpack

from contract import CORE, encode, pin, read, stamp
from native_check import _axis, _clocks, _fields, _grid, _integer
from product import check_deck


def _need(ok):
    if not ok:
        raise ValueError("inconsistent provisional deck")


def _members(deck, grid):
    _need(isinstance(deck, Path) and isinstance(grid, Path) and
          deck.is_absolute() and grid.is_absolute() and deck.name == "candidate.itd")
    sidecar = deck.with_name("producer.json")
    _need({deck, sidecar} == set(deck.parent.iterdir()))
    versions = tuple(map(stamp, (deck, sidecar, grid)))
    _need(versions[1][2] > 0)
    return versions


def _inventory(wire, count):
    _fields(wire, "keys stored fills listBytes listSha256 cubeBytes packetSha256 "
                  "wireBytes wireSha256 ordinalSha256 canonicalOrder")
    _need(_integer(wire["keys"], 0, 6144) == count)
    stored = _integer(wire["stored"], 0, count)
    _need(_integer(wire["fills"]) == count - stored and
          _integer(wire["cubeBytes"]) == stored * 64**3 and
          _integer(wire["wireBytes"]) == 44 + 8 * count + (4 + 64**3) * stored)
    _integer(wire["listBytes"], 1, max(1, count * 137))
    _need(all(pin(wire[k]) for k in
              ("listSha256", "wireSha256", "packetSha256", "ordinalSha256")))
    _need(type(wire["canonicalOrder"]) is bool and (stored > 1 or wire["canonicalOrder"]))
    if not stored:
        _need(wire["ordinalSha256"] == sha256(b"").hexdigest() and
              wire["listSha256"] == wire["packetSha256"])
        if not count:
            _need(wire["listSha256"] == sha256(b"\n").hexdigest())
    return stored


def _coverage(deck, data, parent, target, checksum):
    """Check every supported site lies inside an active four-corner cell.

    Count the maximum possible number of adjacent-site AVX2 lanes. A vector
    packet cannot straddle a 128-site row tile, a geometry hole or the right edge.
    """
    _, dx = _axis(parent["w"], target["x"], target["width"])
    _, dy = _axis(parent["h"], target["y"], target["height"])
    cols = len(dx) + 1
    live = [not isnan(x) for x, *_ in iter_unpack("<6f", memoryview(data)[64:])]
    limit = 0
    with deck.open("rb") as f:
        header = f.read(32)
        _need(len(header) == 32 and int.from_bytes(header[28:], "little") == checksum)
        for row, repeat in enumerate(dy):
            flags = bytearray()
            for col, length in enumerate(dx):
                i = row * cols + col
                good = live[i] and live[i+1] and live[i+cols] and live[i+cols+1]
                flags.extend(bytes([good]) * length)
            for i in range(0, len(flags), 128):
                runs = flags[i:i+128].split(b"\x00")
                limit += repeat * sum(len(run) // 4 * 4 for run in runs)
            # check_deck has already verified all mask bytes are 0 or 1.
            valid = flags * repeat
            mask = f.read(len(valid))
            _need(len(mask) == len(valid) and
                  not (int.from_bytes(mask, "little") & ~int.from_bytes(valid, "little")))
    return limit


def _provisional(deck, renderer, request, wire, mode, grid):
    _need(mode in ("direct", "fast") and type(renderer) is dict and type(request) is dict)
    profile = dict(format="ITD1-request-1", sign=1, shift=0, depth=17, block=64,
                   coreSha256=CORE)
    _need(encode({k: request[k] for k in profile}) == encode(profile))
    shape, parent, target = request["shape"], request["parent"], request["target"]
    _need(type(shape) is list and len(shape) == 3 and
          all(type(n) is int and 1 <= n <= 262144 for n in shape))
    _fields(target, "x y width height")
    _fields(parent, "w h W H step")
    before = _members(deck, grid)
    data = read(grid, 64 + 24 * 79**2)
    w, h = parent["w"], parent["h"]
    active, validity = _grid(data, w, h, **target)
    _need(12*w*h <= 96 << 20 and encode(parent) == encode(dict(
        w=w, h=h, W=1+20*(w-1), H=1+20*(h-1), step=20)))
    sites = target["width"] * target["height"]
    _need(_integer(request["geometry"], 0, sites) == active and type(request["keys"]) is list)
    count = len(request["keys"])
    _need(count <= 8 * active)
    stored = _inventory(wire, count)
    support = _integer(renderer["supported"], 0, active if stored else 0)
    size = 32 + 18 * sites
    _need(before[0][2] == size)
    checksum = _integer(renderer["crc32"], 0, 0xffffffff)
    clocks = _clocks(renderer, "knotsNs blocksNs prepareNs sampleNs sealNs publishNs")
    _integer(clocks["totalNs"], 1)
    clocks["loadNs"] = clocks["knotsNs"] + clocks["blocksNs"]

    product = check_deck(deck, target, support)
    max_packet = _coverage(deck, data, parent, target, checksum)
    arena = stored * 64**3
    if mode == "fast":
        batch = _integer(renderer["packetSites"], 0, max_packet)
        _need(batch % 4 == 0)
        counters = dict(packetSites=batch, individualSites=active-batch)
        arena = stored * ((65**3 + 3 + 63) & ~63)
        if 0 < stored < count:
            arena += (65**2 + 65 + 4 + 63) & ~63
    else:
        single = _integer(renderer["singleCubeRays"], 0, active)
        boundary = _integer(renderer["boundarySamples"], 0, 17*(active-single))
        if not count or min(shape) == 1:
            _need(boundary == 17 * active)
        counters = dict(singleCubeRays=single, boundarySamples=boundary)
    slots = 1 << (max(2, 2*count) - 1).bit_length()
    expected = dict(format="ITD1", mode="fused", complete=True, verified=True,
                    backend="direct" if mode == "direct" else "avx2", threads=4,
                    step=20, sign=1, shift=0, depth=17, **target,
                    sites=sites, active=active, supported=support, blocks=count,
                    stored=stored, zeroBlocks=count-stored, blockBytes=stored*64**3,
                    directoryBytes=16*slots, arenaBytes=arena, knotBytes=len(data),
                    outputBytes=size, crc32=checksum, validityCrc32=validity,
                    **counters, **clocks)
    _need(encode(renderer) == encode(expected) and before == _members(deck, grid))
    return product


def provisional(*, deck, renderer, request, wire, mode, grid):
    """Return only {sha256, bytes, supported}. No source or accuracy claim."""
    try:
        return _provisional(deck, renderer, request, wire, mode, grid)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError):
        raise ValueError("provisional deck refused") from None
