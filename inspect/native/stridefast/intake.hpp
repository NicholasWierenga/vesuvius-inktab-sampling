// SPDX-License-Identifier: MIT
// Linux C++20. As in nativeview, inputs must remain stationary throughout loading.
#pragma once

#include "kernel.hpp"
#include "load.hpp"

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace simdfast {

// Parse only the index. A worker can then read directly into its reusable scratch
// without retaining nativeview's additional, unpadded copy of every stored cube.
inline std::vector<Block> parse(const std::filesystem::path& manifest, Shape shape,
                                nativeview::intake::Input& root) {
    using nativeview::intake::Input;
    using nativeview::intake::index;
    for (const int n : {shape.x, shape.y, shape.z})
        if (n < 1 || n > 262144) throw std::runtime_error("Invalid volume extent");

    const auto parent = manifest.has_parent_path() ? manifest.parent_path() : ".";
    Input list;
    root.open(AT_FDCWD, parent, true);
    list.open(root.get(), manifest.filename());
    const auto bytes = list.length();
    if (bytes > 8u * 1024 * 1024) throw std::runtime_error("Manifest exceeds 8 MiB");
    std::string body(bytes, '\0');
    list.read_all(body.data(), bytes);
    if (body.find('\0') != std::string::npos) throw std::runtime_error("NUL in manifest");

    // Use nativeview's 12-bit fields to preserve its ascending (bz, by, bx) order.
    std::map<::direct::Key, std::string> names;
    std::istringstream lines(std::move(body));
    for (std::string line; std::getline(lines, line);) {
        std::istringstream fields(std::move(line));
        std::string z, y, x, name, extra;
        if (!(fields >> z)) continue;
        if (!(fields >> y >> x >> name) || (fields >> extra))
            throw std::runtime_error("Expected bz by bx relative_filename or bz by bx -");
        const auto key = ::direct::block_key(index(x, unsigned(shape.x)), index(y, unsigned(shape.y)),
                                             index(z, unsigned(shape.z)));
        std::replace(name.begin(), name.end(), '\\', '/');
        if (name.empty() || name.size() > 4095 || name.front() == '/' || name.find(':') != std::string::npos)
            throw std::runtime_error("Expected a relative block path of at most 4095 bytes");
        if (names.size() == 6144) throw std::runtime_error("More than 6144 block declarations");
        if (!names.emplace(key, std::move(name)).second)
            throw std::runtime_error("Duplicate block key");
    }
    if (!lines.eof() || lines.bad()) throw std::runtime_error("Manifest parse failure");

    std::vector<Block> blocks;
    blocks.reserve(names.size());
    for (const auto& [key, name] : names) {
        Block b{};
        b.x = int(key & 4095);
        b.y = int((key >> 12) & 4095);
        b.z = int(key >> 24);
        if (name != "-") {
            const std::filesystem::path local(name);
            for (const auto& component : local)
                if (component == "..") throw std::runtime_error("Parent traversal in input path");
            b.file = local;
        }
        blocks.push_back(std::move(b));
    }
    return blocks;
}

// Only for stored entries. Every cube, including clipped edges, has 64^3
// uint8 bytes, X contiguous. The caller clips to shape when packing its apron.
inline void read_cube(int parent_fd, const Block& block, std::uint8_t* dst) {
    try {
        if (block.file.empty() || !dst) throw std::runtime_error("Expected stored block and scratch");
        nativeview::intake::Input cube;
        cube.open(parent_fd, block.file);
        if (cube.length() != ::direct::cube_bytes) throw std::runtime_error("Expected full 64-cube");
        cube.read_all(dst, ::direct::cube_bytes);
    } catch (const std::runtime_error& error) {
        throw std::runtime_error("Block bz by bx " + std::to_string(block.z) + " " +
            std::to_string(block.y) + " " + std::to_string(block.x) + ": " + error.what());
    }
}

} // namespace simdfast
