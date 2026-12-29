// SPDX-License-Identifier: MIT
#pragma once

#include <bit>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#ifdef _OPENMP
#include <omp.h>
#endif

namespace simdfast {
namespace itd_crc {

using word = std::uint32_t;
using byte = std::uint8_t;

// A linear map is stored as its images of the 32 one-bit words.
constexpr word apply(const word* map, word bits) noexcept {
    word sum = 0;
    while (bits) {
        sum ^= map[std::countr_zero(bits)];
        bits &= bits - 1;
    }
    return sum;
}

// Reflected IEEE CRC-32. x86 CRC32 instructions use a different polynomial.
// slice[j][b] feeds b into a zero register, then j zero bytes.
// advance[j] advances an arbitrary raw register by 2^j zero bytes.
struct Tables {
    word slice[8][256]{};
    word advance[32][32]{};

    constexpr Tables() noexcept {
        for (word b = 0; b < 256; ++b) {
            word r = b;
            for (auto& row : slice) {
                for (unsigned k = 0; k < 8; ++k)
                    r = (r >> 1) ^ ((r & 1u) ? 0xedb88320u : 0u);
                row[b] = r;
            }
        }
        for (unsigned i = 0; i < 32; ++i) {
            const word bit = word{1} << i;
            advance[0][i] = (bit >> 8) ^ slice[0][bit & 255u];
        }
        for (unsigned j = 1; j < 32; ++j)
            for (unsigned i = 0; i < 32; ++i)
                advance[j][i] = apply(advance[j - 1], advance[j - 1][i]);
    }
};
inline constexpr Tables tables{};

constexpr word checksum(const byte* p, word n, word prior = 0) noexcept {
    const auto& t = tables.slice;
    word r = ~prior;
    while (n >= 8) {
        // Unaligned little-endian input, including slices starting mid-plane.
        r ^= word{p[0]} | (word{p[1]} << 8) | (word{p[2]} << 16) | (word{p[3]} << 24);
        r = t[7][r & 255u] ^ t[6][(r >> 8) & 255u] ^ t[5][(r >> 16) & 255u] ^
            t[4][r >> 24] ^ t[3][p[4]] ^ t[2][p[5]] ^ t[1][p[6]] ^ t[0][p[7]];
        p += 8;
        n -= 8;
    }
    for (; n; --n, ++p) r = t[0][(r ^ *p) & 255u] ^ (r >> 8);
    return ~r;
}

// Two starting states fed the same suffix differ by their XOR advanced
// through that many zero bytes. The complements cancel in the difference.
// Thus CRC(A || B) = advance(CRC(A), length(B)) XOR CRC(B).
constexpr word join(word left, word right, word right_bytes) noexcept {
    while (right_bytes) {
        left = apply(tables.advance[std::countr_zero(right_bytes)], left);
        right_bytes &= right_bytes - 1;
    }
    return left ^ right;
}

static_assert([] {
    constexpr byte v[] = {49, 50, 51, 52, 53, 54, 55, 56, 57};  // "123456789"
    for (word cut = 0; cut <= 9; ++cut) {
        const word a = checksum(v, cut);
        const word b = checksum(v + cut, 9 - cut);
        if (join(a, b, 9 - cut) != 0xcbf43926u ||
            checksum(v + cut, 9 - cut, a) != 0xcbf43926u) return false;
    }
    return true;
}());

inline word body(const byte* p, word bytes, word header, int threads) {
    constexpr int limit = 64;
    if (threads == 1 || bytes < 65536u) return checksum(p, bytes, header);
    const int parts = threads < limit ? threads : limit;
    word partial[limit];
    const auto boundary = [bytes, parts](int i) noexcept {
        return static_cast<word>((std::uint64_t{bytes} * i) / parts);
    };

    // Every logical slice has exactly one writer. Refuse a shortened team.
    int actual = parts;
    // The implicit join makes all partials visible before the ordered fold.
#ifdef _OPENMP
#pragma omp parallel for schedule(static) num_threads(parts)
#endif
    for (int i = 0; i < parts; ++i) {
#ifdef _OPENMP
        if (i == 0) actual = omp_get_num_threads();
#endif
        const word first = boundary(i);
        partial[i] = checksum(p + first, boundary(i + 1) - first, i ? 0u : header);
    }
    if (actual != parts) throw std::runtime_error("CRC team size mismatch");
    word result = partial[0];
    for (int i = 1; i < parts; ++i)
        result = join(result, partial[i], boundary(i + 1) - boundary(i));
    return result;
}

}  // namespace itd_crc

// Exclusive writable packet of 32 + 18*width*height bytes. Caller has finished
// the binary support and 17 offset planes (-8 through +8), checked support
// against their union and counted it. Only the 32-byte header is changed.
// Invalid arguments throw before any write. No heap or payload copy. CRC
// storage is 12 KiB immutable tables + at most 256 bytes of partials per call,
// plus scalar locals and the OpenMP runtime's own team resources.
inline void seal(std::uint8_t* packet, std::uint32_t width, std::uint32_t height,
                 std::uint32_t x, std::uint32_t y, std::uint32_t supported, int threads) {
    constexpr std::uint32_t bound = 2'147'483'647u;
    if (!packet || !width || !height || width > 1536 || height > 1536 ||
        x > bound - width || y > bound - height || supported > width * height ||
        threads < 1)
        throw std::invalid_argument("invalid ITD1 packet, rectangle, support count or threads");

    const auto put = [packet](unsigned offset, std::uint32_t value) noexcept {
        for (unsigned i = 0; i < 4; ++i)
            packet[offset + i] = static_cast<std::uint8_t>(value >> (8 * i));
    };
    put(0, 0x31445449u);
    put(4, width);
    put(8, height);
    put(12, x);
    put(16, y);
    put(20, 0x00110001u);  // +1 sign, zero shift, depth 17, zero reserved
    put(24, supported);

    // Skip the checksum slot itself, even if it contains arbitrary old bytes.
    const auto prefix = itd_crc::checksum(packet, 28);
    put(28, itd_crc::body(packet + 32, 18u * width * height, prefix, threads));
}

}  // namespace simdfast
