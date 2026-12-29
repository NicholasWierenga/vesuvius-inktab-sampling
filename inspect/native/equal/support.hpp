// SPDX-License-Identifier: MIT
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <stdexcept>

#if defined(__AVX2__)
#include <bit>
#include <cstring>
#include <immintrin.h>
#endif

namespace itd {

struct Counts {
    std::uint32_t supported{};
    std::array<std::uint32_t, 17> nonzero{};
};

// Site i is supported when any plane is nonzero, even with a black center.
// The caller separately checks the header against the returned count.
inline Counts check_support(std::span<const std::uint8_t> mask,
                            std::span<const std::uint8_t> raw) {
    Counts counts;
    const auto n = mask.size();
    if (n == 0 || n > 4'194'304 || raw.size() != counts.nonzero.size() * n)
        throw std::runtime_error("Invalid ITD1 mask or plane length");
    constexpr auto mismatch = "ITD1 support is nonbinary or disagrees with the stack";
    std::size_t i = 0;

#if defined(__AVX2__)
    // Each bit identifies one of 32 sites. Unaligned planes are allowed.
    const auto matching = [](const std::uint8_t* p, __m256i value) {
        __m256i bytes;
        std::memcpy(&bytes, p, sizeof bytes);
        return static_cast<std::uint32_t>(
            _mm256_movemask_epi8(_mm256_cmpeq_epi8(bytes, value)));
    };
    const auto zero = _mm256_setzero_si256();
    const auto one = _mm256_set1_epi8(1);
    constexpr std::size_t lanes = 4;
    for (; n - i >= 32 * lanes; i += 32 * lanes) {
        std::array<std::uint32_t, lanes> any{};
        for (std::size_t d = 0; d < counts.nonzero.size(); ++d) {
            const auto* plane = raw.data() + d * n + i;
            std::uint32_t live = 0;
            for (std::size_t k = 0; k < lanes; ++k) {
                const auto bits = ~matching(plane + 32 * k, zero);
                any[k] |= bits;
                live += static_cast<std::uint32_t>(std::popcount(bits));
            }
            counts.nonzero[d] += live;
        }
        for (std::size_t k = 0; k < lanes; ++k) {
            const auto* p = mask.data() + i + 32 * k;
            // Both comparisons matter. A byte of 2 matches neither set.
            if (matching(p, one) != any[k] || matching(p, zero) != ~any[k])
                throw std::runtime_error(mismatch);
            counts.supported += static_cast<std::uint32_t>(std::popcount(any[k]));
        }
    }
#endif

    // Portable path and bounded tail. Traverse consecutive bytes per plane.
    constexpr std::size_t block = 512;
    for (; i < n; i += block) {
        const auto length = std::min(block, n - i);
        std::array<std::uint8_t, block> any{};
        for (std::size_t d = 0; d < counts.nonzero.size(); ++d) {
            const auto* plane = raw.data() + d * n + i;
            std::uint32_t live = 0;
            for (std::size_t j = 0; j < length; ++j) {
                any[j] |= plane[j];
                live += static_cast<std::uint32_t>(plane[j] != 0);
            }
            counts.nonzero[d] += live;
        }
        for (std::size_t j = 0; j < length; ++j) {
            const auto expected = static_cast<std::uint8_t>(any[j] != 0);
            if (mask[i + j] != expected)
                throw std::runtime_error(mismatch);
            counts.supported += expected;
        }
    }
    return counts;
}

} // namespace itd
