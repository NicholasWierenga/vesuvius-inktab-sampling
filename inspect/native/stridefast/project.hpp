// SPDX-License-Identifier: MIT
#pragma once

#include "sampler.hpp"
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <cstddef>
#include <vector>

namespace streamfast {

// As for the sampler, compile with -ffp-contract=off and IEEE arithmetic.
// Use nearest-even rounding with gradual underflow on every worker.
static_assert(FLT_EVAL_METHOD == 0 && FLT_MANT_DIG == 24 && DBL_MANT_DIG == 53);

// A borrowed, checked rectangle of the parent's processed P,N knots (sign +1).
// The caller validates the entire rectangle, including the second row and
// column of each addressed cell, and keeps it immutable during projection.
struct Projection {
private:
    struct Axis { double fraction; unsigned offset; };

    static Axis split(unsigned pixel, unsigned knots, unsigned first) noexcept {
        // Divide in the parent frame. Subtracting a crop origin before the
        // division can change the low bits. The final knot uses fraction 1.
        const double q = static_cast<double>(pixel) / 20.0;
        const unsigned cell = std::min(static_cast<unsigned>(q), knots - 2);
        return {q - cell, cell - first};
    }

    const direct::Ray* data_;
    unsigned pitch_, top_, rows_;
    std::vector<Axis> columns_;

public:
    Projection(const direct::Ray* packed, unsigned stride, unsigned leftKnot,
               unsigned topKnot, unsigned parentWKnots, unsigned parentHKnots,
               unsigned x0, unsigned width)
        : data_(packed), pitch_(stride), top_(topKnot), rows_(parentHKnots) {
        columns_.reserve(width);
        for (unsigned i = 0; i < width; ++i)
            columns_.push_back(split(x0 + i, parentWKnots, leftKnot));
    }

    // True denotes present geometry, independent of sampled CT support.
    bool ray(unsigned localX, unsigned globalY, direct::Ray& out) const noexcept {
        const Axis x = columns_[localX], y = split(globalY, rows_, top_);
        const auto* upper = data_ + std::size_t(y.offset) * pitch_ + x.offset;
        const auto* lower = upper + pitch_;
        // A checked hole has NaN in all three P components. Even a corner
        // with zero interpolation weight invalidates the whole ray.
        if (std::isnan(upper[0][0]) || std::isnan(upper[1][0]) ||
            std::isnan(lower[0][0]) || std::isnan(lower[1][0])) {
            out = {};
            return false;
        }

        const double a = x.fraction, b = y.fraction;
        const double tl = (1.0 - a) * (1.0 - b), tr = a * (1.0 - b);
        const double bl = (1.0 - a) * b, br = a * b;
        direct::Ray result;
        for (std::size_t c = 0; c < result.size(); ++c) {
            // Keep the JS left fold, including the sign of an all -0 sum.
            const double pair = upper[0][c] * tl + upper[1][c] * tr;
            const double three = pair + lower[0][c] * bl;
            result[c] = static_cast<float>(three + lower[1][c] * br);
        }
        out = result;
        return true;
    }
};

} // namespace streamfast
