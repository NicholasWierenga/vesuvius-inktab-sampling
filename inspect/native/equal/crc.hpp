// SPDX-License-Identifier: MIT
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace itd {
namespace crc_detail {

// Entry [k][b] is the reflected IEEE remainder of byte b and k zero bytes
// starting at register zero. All 16 slices together use 16 KiB.
alignas(64) inline constexpr auto slices = [] {
    std::array<std::array<std::uint32_t, 256>, 16> t{};
    for (std::size_t b = 0; b < 256; ++b) {
        auto r = static_cast<std::uint32_t>(b);
        for (int bit = 0; bit < 8; ++bit)
            r = (r >> 1) ^ ((r & 1u) ? 0xedb88320u : 0u);
        t[0][b] = r;
    }
    for (std::size_t k = 1; k < t.size(); ++k) {
        for (std::size_t b = 0; b < 256; ++b) {
            const auto r = t[k - 1][b];
            t[k][b] = (r >> 8) ^ t[0][r & 255u];
        }
    }
    return t;
}();

} // namespace crc_detail

// CRC-32/ISO-HDLC. Pass the previous return value to continue over a new span.
[[nodiscard]] inline std::uint32_t crc32(std::span<const std::uint8_t> bytes,
                                         std::uint32_t previous = 0) noexcept {
    const auto& t = crc_detail::slices;
    auto r = previous ^ 0xffffffffu;
    const auto* p = bytes.data();
    auto n = bytes.size();
    for (; n >= 16; n -= 16, p += 16) {
        // Fold the incoming register into the first four bytes, least-significant
        // byte first. Byte loads work at any alignment and in either host order.
        r = t[15][p[0] ^ (r & 255u)]         ^ t[14][p[1] ^ ((r >> 8) & 255u)]
          ^ t[13][p[2] ^ ((r >> 16) & 255u)] ^ t[12][p[3] ^ (r >> 24)]
          ^ t[11][p[4]] ^ t[10][p[5]] ^ t[9][p[6]]  ^ t[8][p[7]]
          ^ t[7][p[8]]  ^ t[6][p[9]]  ^ t[5][p[10]] ^ t[4][p[11]]
          ^ t[3][p[12]] ^ t[2][p[13]] ^ t[1][p[14]] ^ t[0][p[15]];
    }
    for (; n != 0; --n, ++p)
        r = (r >> 8) ^ t[0][(r ^ *p) & 255u];
    return r ^ 0xffffffffu;
}

} // namespace itd
