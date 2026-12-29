"""Admit one explicit local Zarr v3 array layout. No storage access or decoding."""

from copy import deepcopy
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Layout:
    shape: tuple[int, int, int]
    codecs: tuple[dict, ...]


def _require(ok, field):
    if not ok:
        raise ValueError(f"Unsupported Zarr layout at {field}")


def _dimensions(value, field):
    _require(type(value) is list and len(value) == 3 and
             all(type(n) is int and 1 <= n <= 262144 for n in value), field)
    return tuple(value)


def _configuration(item, name, fields):
    _require(type(item) is dict and item.keys() == {"name", "configuration"} and
             item["name"] == name, name)
    config = item["configuration"]
    _require(type(config) is dict and config.keys() == fields, name + ".configuration")
    return config


def parse_layout(meta: dict) -> Layout:
    """Parse a single array's JSON object. The caller confirms ZYX if unnamed.

    Supply duplicate-free JSON. The decoder must separately admit the entire
    inner codec chain before interpreting any body or empty declaration.
    """
    _require(type(meta) is dict and meta.keys() <= {
        "zarr_format", "node_type", "shape", "data_type", "fill_value",
        "chunk_grid", "chunk_key_encoding", "codecs", "attributes",
        "dimension_names", "storage_transformers",
    }, "array metadata")
    _require(type(meta.get("zarr_format")) is int and meta["zarr_format"] == 3 and
             meta.get("node_type") == "array", "zarr_format or node_type")
    shape = _dimensions(meta.get("shape"), "shape")
    _require(meta.get("dimension_names") in (None, ["z", "y", "x"], ["Z", "Y", "X"]),
             "dimension_names")
    _require(type(meta.get("attributes", {})) is dict, "attributes")
    _require(meta.get("storage_transformers", []) == [], "storage_transformers")
    _require(meta.get("data_type") == "uint8" and type(meta.get("fill_value")) is int
             and meta["fill_value"] == 0, "data_type or fill_value")

    grid = _configuration(meta.get("chunk_grid"), "regular", {"chunk_shape"})
    _require(_dimensions(grid["chunk_shape"], "chunk_grid") == (1024,) * 3, "chunk_grid")
    encoding = _configuration(meta.get("chunk_key_encoding"), "default", {"separator"})
    _require(encoding["separator"] == "/", "chunk_key_encoding.separator")

    outer = meta.get("codecs")
    _require(type(outer) is list and len(outer) == 1, "codecs")
    sharding = _configuration(outer[0], "sharding_indexed", {
        "chunk_shape", "codecs", "index_codecs", "index_location",
    })
    _require(_dimensions(sharding["chunk_shape"], "inner chunk_shape") == (64,) * 3,
             "inner chunk_shape")
    _require(sharding["index_location"] == "end", "index_location")
    index = sharding["index_codecs"]
    _require(type(index) is list and len(index) == 2, "index_codecs")
    order = _configuration(index[0], "bytes", {"endian"})
    _require(order["endian"] == "little", "index byte order")
    _require(index[1] in ({"name": "crc32c"}, {"name": "crc32c", "configuration": {}}),
             "index checksum")

    inner = sharding["codecs"]
    _require(type(inner) is list and inner and all(
        type(codec) is dict and type(codec.get("name")) is str and codec["name"] and
        type(codec.get("configuration", {})) is dict for codec in inner
    ), "inner codecs")
    return Layout(shape, tuple(deepcopy(inner)))


def shard_key(zyx) -> str:
    """Map a global 64-cube index to its array-relative key. Check shape upstream."""
    if (type(zyx) not in (tuple, list) or len(zyx) != 3 or
            any(type(i) is not int or not 0 <= i < 4096 for i in zyx)):
        raise ValueError("Expected three ZYX chunk indices in 0..4095")
    return "c/" + "/".join(str(i // 16) for i in zyx)
