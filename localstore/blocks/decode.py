"""Fixed inner codecs for one scalar uint8, C-order 64 x 64 x 64 ZYX block."""

from struct import unpack_from


SIZE = 64**3
MAX_ENCODED = 4 * SIZE + 131072


def check_codecs(codecs):
    """Validate the inner JSON list without loading a decoder."""
    if type(codecs) not in (list, tuple) or len(codecs) not in (1, 2) or any(
            type(entry) is not dict for entry in codecs):
        raise ValueError("Expected an inner codec list")
    codecs = list(codecs)
    plain = {"name": "bytes"}
    if codecs == [plain] or codecs == [{"name": "bytes", "configuration": {"endian": "little"}}]:
        return "raw"
    if len(codecs) == 2 and codecs[0] == plain:
        config = codecs[1].get("configuration")
        if (type(config) is dict and type(config.get("quant")) is int and
                codecs[1] == {"name": "vc-delta3d",
                              "configuration": {"predictor": "fast", "quant": 1}}):
            return "vc-delta3d"
    raise ValueError("Unsupported inner codec chain")


def _legacy(frame):
    if len(frame) < 596 or len(frame) % 4:
        raise ValueError("Invalid D3D1 frame size")
    version, width, quant, flags = frame[4:8]
    if ((version, width) != (1, 1) or quant > 1 or
            (flags != 1 and flags not in range(129, 256, 16)) or
            unpack_from("<3I", frame, 8) != (64, 64, 64)):
        raise ValueError("Unsupported D3D1 scalar layout")
    tables = unpack_from("<256H8Q", frame, 20)
    if sum(tables[:256]) != 4096 or any(not 2**31 <= v < 2**63 for v in tables[256:]):
        raise ValueError("Invalid D3D1 entropy tables")


def _uint(fields):
    """One canonical unsigned 32-bit LEB128 control, confined to the header."""
    value = 0
    for group in range(5):
        b = next(fields, None)
        if b is None or (group == 4 and b > 15) or (group and b == 0):
            raise ValueError("Invalid NCF1 control")
        value |= (b & 127) << (7 * group)
        if b < 128:
            return value
    raise ValueError("Overlong NCF1 control")


def _preset(frame):
    length, = unpack_from("<I", frame, 4)
    end = 8 + length
    if not 14 <= length <= min(1 << 20, len(frame) - 10):
        raise ValueError("Invalid NCF1 header extent")
    fields = iter(memoryview(frame)[8:end])
    dims = tuple(_uint(fields) for _ in range(3))
    mode, models, count, selector = (_uint(fields) for _ in range(4))
    edge, kind = divmod(mode, 256)
    if dims != (64, 64, 64) or edge not in (2, 4, 8, 16, 32) or kind > 1:
        raise ValueError("Unsupported NCF1 scalar layout")
    if models > 4 or not 1 <= count <= 60 or not 2 <= selector <= len(frame) - end:
        raise ValueError("Invalid NCF1 table or selector size")
    tag, index = frame[end:end+2]
    if (tag > 2 or (tag == 0 and (selector != 2 or index >= count)) or
            (tag == 2 and not 1 <= index <= 8)):
        raise ValueError("Invalid NCF1 selector")
    if any(_uint(fields) > 255 for _ in range(5 * models)):
        raise ValueError("Invalid NCF1 model")
    menu = [tuple(_uint(fields) for _ in range(5)) for _ in range(count)]
    entropy = _uint(fields)
    remaining = len(frame) - end - selector
    if entropy == 0:
        # Accept only the canonical residual-free scalar zero encoding.
        if ((edge, kind, models, tag, remaining) != (4, 1, 0, 0, 0) or
                menu != [(12, 255, 0, 0, 0)] or
                tuple(next(fields, None) for _ in range(3)) != (0, 0, None)):
            raise ValueError("Unsupported NCF1 zero frame")
        return True
    if entropy != 1 or not remaining or (tag == 0 and menu[index][0] == 12):
        raise ValueError("Invalid NCF1 residual framing")
    return False


def _native():
    from importlib.metadata import version

    try:
        if version("vc-delta3d") != "0.3.2":
            raise RuntimeError("Expected vc-delta3d 0.3.2")
        from vc_delta3d import decompress
    except ImportError as exc:
        raise RuntimeError("A trusted local vc-delta3d 0.3.2 decoder is required") from exc

    def decode(frame):
        view = memoryview(decompress(frame, SIZE))
        if view.ndim != 1 or view.format != "B" or not view.c_contiguous or view.nbytes != SIZE:
            raise ValueError("Unexpected native decoder output")
        return view.tobytes()

    return decode


def _cube(data):
    if type(data) is not bytes or len(data) != SIZE:
        raise ValueError("Expected exactly 262144 immutable uint8 bytes")
    return data


def make_decoder(codecs, *, decode=None):
    """Bind a trusted decoder once. No module or symbol comes from metadata."""
    kind = check_codecs(codecs)
    if decode is None and kind == "vc-delta3d":
        decode = _native()
    if decode is not None and not callable(decode):
        raise TypeError("Expected a trusted local decoder")

    def unpack(payload):
        if kind == "raw":
            data = _cube(payload)
            if decode is not None and _cube(decode(data)) != data:
                raise ValueError("Raw decoder changed the input bytes")
            return data
        if type(payload) is not bytes or not 8 <= len(payload) <= MAX_ENCODED:
            raise ValueError("Invalid compressed payload type or length")
        if payload.startswith(b"NCF1"):
            zero = _preset(payload)
        elif payload.startswith(b"D3D1"):
            _legacy(payload)
            zero = False
        else:
            raise ValueError("Unsupported scalar frame")
        raw = _cube(decode(payload))
        if zero and raw.count(b"\x00") != SIZE:
            raise ValueError("Nonzero output from a scalar zero frame")
        return raw

    return unpack
