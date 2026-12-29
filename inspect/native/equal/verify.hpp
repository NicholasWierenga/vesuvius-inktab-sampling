// SPDX-License-Identifier: MIT
#pragma once

#include "crc.hpp"
#include "support.hpp"
#include <cstddef>
#include <cstdint>
#include <span>
#include <stdexcept>

namespace itd {

inline constexpr std::size_t min_bytes = 32 + 18;
inline constexpr std::size_t max_bytes = 32 + 18 * 4194304;

struct Registration {
    std::uint32_t width, height, x, y;
    int sign, shift;
    bool operator==(const Registration&) const = default;
};

struct Report : Registration {
    Counts counts;
    std::size_t sites() const noexcept { return std::size_t(width) * height; }
    std::size_t raw_offset() const noexcept { return 32 + sites(); }
    std::size_t raw_bytes() const noexcept { return 17 * sites(); }
};

inline bool valid(const Registration& r) noexcept {
    return r.width >= 1 && r.width <= 4096 && r.height >= 1 && r.height <= 4096 &&
           r.width * r.height <= 4194304 &&
           r.x <= 2147483647u - r.width && r.y <= 2147483647u - r.height &&
           (r.sign == 1 || r.sign == -1) && r.shift >= -6 && r.shift <= 6 &&
           r.shift % 2 == 0;
}

// The span must stay immutable and accessible throughout this call.
[[nodiscard]] inline Report verify(std::span<const std::uint8_t> file,
                                   const Registration* expected = nullptr) {
    if (file.size() < min_bytes || file.size() > max_bytes)
        throw std::runtime_error("ITD1 file size outside limits");
    if (file[0] != 'I' || file[1] != 'T' || file[2] != 'D' || file[3] != '1' ||
        file[22] != 17 || file[23] != 0)
        throw std::runtime_error("invalid ITD1 signature, depth or reserved byte");

    auto u32 = [&](std::size_t i) {
        return std::uint32_t(file[i]) | (std::uint32_t(file[i+1]) << 8) |
               (std::uint32_t(file[i+2]) << 16) | (std::uint32_t(file[i+3]) << 24);
    };
    auto signed_byte = [](int b) { return b < 128 ? b : b - 256; };
    const Registration reg{u32(4), u32(8), u32(12), u32(16),
                           signed_byte(file[20]), signed_byte(file[21])};
    if (!valid(reg) || (expected && reg != *expected))
        throw std::runtime_error("invalid or unexpected ITD1 registration");

    const auto n = std::size_t(reg.width) * reg.height;
    if (file.size() != 32 + 18*n || u32(24) > n)
        throw std::runtime_error("inconsistent ITD1 length or count");
    if (crc32(file.subspan(32), crc32(file.first(28))) != u32(28))
        throw std::runtime_error("ITD1 checksum mismatch");

    const auto counts = check_support(file.subspan(32, n), file.subspan(32 + n));
    if (counts.supported != u32(24))
        throw std::runtime_error("supported site count mismatch");
    return Report{reg, counts};
}

} // namespace itd
