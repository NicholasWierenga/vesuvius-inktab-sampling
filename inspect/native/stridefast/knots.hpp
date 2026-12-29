// SPDX-License-Identifier: MIT
#pragma once

#include "sampler.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace streamfast {

struct Knots {
    unsigned w, h, x, y, width, height, left, top, cols, rows;
    std::vector<direct::Ray> data;  // row-major XYZ, NX NY NZ from the full parent
};

// Linux, little-endian IEEE as required by sampler.hpp. The caller authenticates
// the stationary file, parent registration and intended target independently.
inline Knots read_knots(const std::filesystem::path& path) {
    if (path.empty() || path.native().find('\0') != std::string::npos)
        throw std::runtime_error("SK20 invalid path");
    struct Input {
        int fd;
        ~Input() { if (fd >= 0) ::close(fd); }
    } file{::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY)};
    struct stat before{};
    if (file.fd < 0 || ::fstat(file.fd, &before) || !S_ISREG(before.st_mode))
        throw std::runtime_error("SK20 expected a regular file");

    auto read_some = [&](void* dst, std::size_t bytes) {
        ssize_t n;
        do { n = ::read(file.fd, dst, bytes); } while (n < 0 && errno == EINTR);
        if (n < 0) throw std::runtime_error("SK20 read failed");
        return static_cast<std::size_t>(n);
    };
    auto exact = [&](std::span<std::byte> dst) {
        while (!dst.empty()) {
            const auto n = read_some(dst.data(), dst.size());
            if (!n) throw std::runtime_error("SK20 truncated");
            dst = dst.subspan(n);
        }
    };

    std::array<std::uint32_t, 16> a{};
    exact(std::as_writable_bytes(std::span{a}));
    if (std::memcmp(a.data(), "SK20", 4) || a[1] != 1 || a[2] != 20 ||
        a[3] != 1 || a[15] != 0)
        throw std::runtime_error("SK20 magic, version, pitch, sign or reserved word");
    Knots k{a[4], a[5], a[6], a[7], a[8], a[9], a[10], a[11], a[12], a[13], {}};

    // The last parent pixel belongs to the preceding cell. Include both
    // corners even at zero fraction, where a neighboring hole still matters.
    auto axis = [](unsigned knots, unsigned start, unsigned count,
                   unsigned first, unsigned packed) {
        if (knots < 2 || knots > 1048576 || count < 1 || count > 1536) return false;
        const auto extent = 1 + std::uint64_t{20} * (knots - 1);
        const auto end = std::uint64_t{start} + count;
        if (extent > 2147483647u || end > extent) return false;
        const auto lo = std::min(start / 20, knots - 2);
        const auto hi = std::min(static_cast<unsigned>(end - 1) / 20, knots - 2);
        return first == lo && packed == hi - lo + 2;
    };
    if (!axis(k.w, k.x, k.width, k.left, k.cols) ||
        !axis(k.h, k.y, k.height, k.top, k.rows))
        throw std::runtime_error("SK20 invalid parent, target or corner rectangle");

    // At most 79 by 79 knots, independent of parent area.
    const auto count = std::size_t{k.cols} * k.rows;
    const auto bytes = count * sizeof(direct::Ray);
    if (bytes != a[14] || before.st_size != static_cast<off_t>(64 + bytes))
        throw std::runtime_error("SK20 length mismatch");
    k.data.resize(count);
    exact(std::as_writable_bytes(std::span{k.data}));
    unsigned char tail;
    struct stat after{};
    if (read_some(&tail, 1) || ::lstat(path.c_str(), &after) ||
        after.st_dev != before.st_dev || after.st_ino != before.st_ino ||
        after.st_size != before.st_size ||
        after.st_mtim.tv_sec != before.st_mtim.tv_sec ||
        after.st_mtim.tv_nsec != before.st_mtim.tv_nsec ||
        after.st_ctim.tv_sec != before.st_ctim.tv_sec ||
        after.st_ctim.tv_nsec != before.st_ctim.tv_nsec)
        throw std::runtime_error("SK20 changed during read");
    const int fd = file.fd;
    file.fd = -1;
    if (::close(fd)) throw std::runtime_error("SK20 close failed");

    for (const auto& p : k.data) {
        const bool hole = std::isnan(p[0]);
        for (unsigned j = 0; j < 3; ++j) {
            if (hole ? !std::isnan(p[j]) : !(p[j] > 0 && p[j] <= 262144))
                throw std::runtime_error("SK20 invalid position");
            const float n = p[j + 3];
            if (!(std::abs(n) <= 1 || (hole && std::isnan(n))))
                throw std::runtime_error("SK20 invalid normal");
        }
    }
    return k;
}

} // namespace streamfast
