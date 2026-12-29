// SPDX-License-Identifier: MIT
#pragma once
#include "knots.hpp"
#include "project.hpp"
#include "sampler.hpp"
#include <algorithm>
#include <cfenv>
#include <cstddef>
#include <cstring>
#include <stdexcept>
#include <omp.h>
#include <xmmintrin.h>

#if !defined(_OPENMP) || !defined(__x86_64__)
#error "Use the x86-64 OpenMP build with strict IEEE rounding"
#endif

namespace streamfast {
inline bool ieee() noexcept {
    // Reject non-nearest rounding, flush-to-zero and denormals-are-zero.
    return std::fegetround() == FE_TONEAREST && (_mm_getcsr() & 0xe040u) == 0;
}
inline Projection projection(const Knots& k) {
    return {k.data.data(),k.cols,k.left,k.top,k.w,k.h,k.x,k.width};
}
struct Result {
    direct::Counts counters{};
    std::size_t active = 0, single_cube = 0;
    bool failed = false;
};

// The cursor's half-open box is exactly its interior fast-path domain.
inline bool fits(double a, double b, unsigned start, unsigned length) noexcept {
    return std::min(a,b) >= double(start) && std::max(a,b) < double(start + length);
}

constexpr unsigned group = 64;
using Stripe = direct::Byte[direct::depths][group];
static_assert(direct::depths == 17);

// First depth seeds (or reuses) the exact raw_control cursor. Skip repeated
// directory checks only if both endpoints lie within the same interior box.
inline bool trace(const direct::Ray& r, const direct::Directory& dir, direct::Shape bounds,
                  direct::Cursor& cursor, Result& tally, Stripe& dst, unsigned j) noexcept {
    const double x=r[0], y=r[1], z=r[2], a=r[3], b=r[4], c=r[5];
    const double x0=x-8*a, y0=y-8*b, z0=z-8*c;
    const auto first = cursor.sample(dir,bounds,tally.counters,x0,y0,z0);
    dst[0][j] = first;
    unsigned any = first;
    const auto base = cursor.origin, end = cursor.limit;
    if (cursor.bytes && fits(x0,x+8*a,base.x,end.x) &&
        fits(y0,y+8*b,base.y,end.y) && fits(z0,z+8*c,base.z,end.z)) {
        ++tally.single_cube;
        if (cursor.bytes == &direct::empty_marker) {
            for (int d=1; d<direct::depths; ++d) dst[d][j]=0;
            return false;
        }
        // Coordinates are nonnegative. Truncation is floor. Recompute the
        // binary64 displacement independently at every signed index.
        for (int d=1; d<direct::depths; ++d) {
            const double t = d-8, u=x+t*a, v=y+t*b, w=z+t*c;
            const unsigned X=unsigned(u), Y=unsigned(v), Z=unsigned(w);
            const auto* p = cursor.bytes + ((Z&63u)<<12) + ((Y&63u)<<6) + (X&63u);
            const auto sample = direct::interior(p,u-X,v-Y,w-Z);
            dst[d][j] = sample;
            any |= sample;
        }
    } else {
        for (int d=1; d<direct::depths; ++d) {
            const double t=d-8;
            const auto sample=cursor.sample(dir,bounds,tally.counters,x+t*a,y+t*b,z+t*c);
            dst[d][j] = sample;
            any |= sample;
        }
    }
    return any != 0;
}

inline Result render(const Knots& k, const Projection& project,
                     const direct::Directory& dir, direct::Shape shape,
                     direct::Byte* valid, direct::Byte* support, direct::Byte* planes,
                     int workers) {
    const auto area = std::size_t(k.width)*k.height;
    Result result;
    // Each worker owns a small block of rows and keeps its own one-cube cursor.
    // Stage plane segments in L1 to avoid conflicting sparse output streams.
    #pragma omp parallel num_threads(workers)
    {
        direct::Cursor cursor;
        Result local;
        local.counters.threads=omp_get_num_threads();
        local.failed=!ieee() || local.counters.threads!=workers;
        alignas(64) Stripe stripe;
        #pragma omp for schedule(dynamic,4) nowait
        for (int row=0; row<static_cast<int>(k.height); ++row) {
            if (local.failed || local.counters.missing!=direct::absent) continue;
            const auto line = std::size_t(row)*k.width;
            for (unsigned begin=0; begin<k.width; begin+=group) {
                const auto n=std::min(group,k.width-begin);
                for (unsigned j=0; j<n; ++j) {
                    const auto site=line+begin+j;
                    direct::Ray ray;
                    const bool present=project.ray(begin+j,k.y+unsigned(row),ray);
                    valid[site]=direct::Byte(present);
                    if (!present || !direct::valid_ray(ray)) {
                        local.failed |= present;
                        support[site]=0;
                        for (auto& depth : stripe) depth[j]=0;
                        continue;
                    }
                    ++local.active;
                    const auto seen=trace(ray,dir,shape,cursor,local,stripe,j);
                    support[site]=direct::Byte(seen);
                    local.counters.support+=seen;
                }
                for (unsigned d=0; d<direct::depths; ++d)
                    std::memcpy(planes+d*area+line+begin,stripe[d],n);
            }
        }
        #pragma omp critical(streamfast_count)
        {
            result.failed |= local.failed;
            result.active += local.active;
            result.single_cube += local.single_cube;
            auto& c=result.counters;
            c.support+=local.counters.support;
            c.refills+=local.counters.refills;
            c.boundary+=local.counters.boundary;
            c.threads=local.counters.threads;
            c.missing=std::min(c.missing,local.counters.missing);
        }
    }
    if (result.failed) throw std::runtime_error("wrong FP mode, team or projected ray");
    if (result.counters.missing!=direct::absent)
        throw std::runtime_error("missing required block");
    return result;
}
} // namespace streamfast
