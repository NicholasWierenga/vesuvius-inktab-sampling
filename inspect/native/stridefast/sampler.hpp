// Independent scalar CPU control. Compile with floating point contraction off.
#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <vector>

#ifdef _OPENMP
#include <omp.h>
#endif
#if defined(__FAST_MATH__)
#error "The direct reference requires IEEE floating point"
#endif

namespace direct {
using Byte = std::uint8_t;
using Key = std::uint64_t;
using Ray = std::array<float, 6>;
struct Shape { unsigned x, y, z; };
constexpr std::size_t cube_bytes = 64 * 64 * 64;
constexpr int depths = 17;
constexpr Key absent = std::numeric_limits<Key>::max();
inline constexpr Byte empty_marker = 0;
static_assert(sizeof(Ray) == 24 && sizeof(double) == 8 && sizeof(int) == 4);
static_assert(std::numeric_limits<float>::is_iec559 && std::numeric_limits<double>::is_iec559);
static_assert(std::endian::native == std::endian::little && sizeof(std::size_t) == 8);

// Only pack coordinates after clipping to the physical grid. Each field is 12 bits.
inline Key block_key(unsigned x, unsigned y, unsigned z) {
    return (Key(z) << 24) | (Key(y) << 12) | x;
}

// Read-only open-addressed table. Storage is proportional to declared blocks,
// even for a single cube at the far end of a 262144^3 logical address space.
class Directory {
    struct Entry { Key key = absent; const Byte* bytes = nullptr; };
    std::vector<Entry> slots;
    unsigned shift;

    std::size_t start(Key key) const {
        return (key * 0x9e3779b97f4a7c15ULL) >> shift;
    }
public:
    explicit Directory(std::size_t count)
        : slots(std::bit_ceil(std::max<std::size_t>(2, count * 2))),
          shift(64u - unsigned(std::countr_zero(slots.size()))) {}

    void add(Key key, const Byte* bytes) {
        auto i = start(key);
        while (slots[i].key != absent) {
            if (slots[i].key == key) throw std::runtime_error("Duplicate block key");
            i = (i + 1) & (slots.size() - 1);
        }
        slots[i] = {key, bytes};
    }
    const Byte* find(Key key) const {
        auto i = start(key);
        while (slots[i].key != key) {
            if (slots[i].key == absent) return nullptr;
            i = (i + 1) & (slots.size() - 1);
        }
        return slots[i].bytes;
    }
    std::size_t bytes() const { return slots.size() * sizeof(Entry); }
};

inline bool valid_ray(const Ray& r) {
    for (float a : r) if (!(std::abs(a) <= 0x1p30f)) return false;
    // A linear coordinate and its rounded binary64 evaluation are monotone
    // over the 17 offsets. Both floor and floor+1 must fit signed int32.
    for (int a = 0; a != 3; ++a) {
        const double pos = r[a], reach = 8.0 * std::abs(double(r[a + 3]));
        if (pos - reach < -2147483648.0 || pos + reach >= 2147483647.0) return false;
    }
    return true;
}

struct Counts {
    std::size_t support = 0, boundary = 0, refills = 0;
    Key missing = absent;
    int threads = 1;
};

inline double blend(double a, double b, double f) {
    return (1.0 - f) * a + f * b;
}
inline Byte quantize(double v) {
    // All terms are nonnegative. Adding 0.5 before truncation can round up
    // the last representable value below a genuine tie.
    const int i = int(v);
    return Byte(i + int(v - i >= 0.5));
}

// One directly addressed 2x2x2 stencil, grouped X then Y then Z.
inline Byte interior(const Byte* p, double fx, double fy, double fz) {
    const double a = blend(p[0],    p[1],    fx);
    const double b = blend(p[64],   p[65],   fx);
    const double c = blend(p[4096], p[4097], fx);
    const double d = blend(p[4160], p[4161], fx);
    return quantize(blend(blend(a, b, fy), blend(c, d, fy), fz));
}

// Handle physical edges and cross-block stencils literally. Skip zero mass
// before consulting the directory, including at the last voxel in a cube.
inline Byte boundary(const Directory& dir, Shape n, Counts& stats,
                     int x, int y, int z, double fx, double fy, double fz) {
    ++stats.boundary;
    if (x < -1 || y < -1 || z < -1 || x >= int(n.x) || y >= int(n.y) || z >= int(n.z))
        return 0;
    double sum = 0;
    for (int k = 0; k < 2; ++k) {
        const unsigned iz = unsigned(z + k);
        const double wz = k ? fz : 1.0 - fz;
        if (iz >= n.z || wz <= 0) continue;
        double plane = 0;
        for (int j = 0; j < 2; ++j) {
            const unsigned iy = unsigned(y + j);
            const double wy = j ? fy : 1.0 - fy;
            if (iy >= n.y || wy <= 0) continue;
            double line = 0;
            for (int i = 0; i < 2; ++i) {
                const unsigned ix = unsigned(x + i);
                const double wx = i ? fx : 1.0 - fx;
                if (ix >= n.x || wx <= 0) continue;
                const Key key = block_key(ix >> 6, iy >> 6, iz >> 6);
                const Byte* p = dir.find(key);
                if (!p) { stats.missing = std::min(stats.missing, key); continue; }
                if (p == &empty_marker) continue;
                line += wx * p[(iz & 63) * 4096 + (iy & 63) * 64 + (ix & 63)];
            }
            plane += wy * line;
        }
        sum += wz * plane;
    }
    return quantize(sum);
}

// One directory entry per worker. A hit proves that BOTH indices on each
// axis lie in the logical volume and in the same physical cube. A miss
// changes only how we obtain the bytes. Each depth is always recomputed.
struct Cursor {
    Shape origin{}, limit{};
    const Byte* bytes = nullptr;

    Byte sample(const Directory& dir, Shape n, Counts& stats,
                double ax, double ay, double az) {
        const double lx = std::floor(ax), ly = std::floor(ay), lz = std::floor(az);
        const int x = int(lx), y = int(ly), z = int(lz);
        const double fx = ax - lx, fy = ay - ly, fz = az - lz;
        unsigned dx = unsigned(x) - origin.x, dy = unsigned(y) - origin.y, dz = unsigned(z) - origin.z;
        // Unsigned subtraction also rejects negative coordinates.
        if ((dx >= limit.x) | (dy >= limit.y) | (dz >= limit.z)) [[unlikely]] {
            if (unsigned(x) >= n.x - 1 || unsigned(y) >= n.y - 1 || unsigned(z) >= n.z - 1 ||
                (x & 63) == 63 || (y & 63) == 63 || (z & 63) == 63)
                return boundary(dir, n, stats, x, y, z, fx, fy, fz);

            ++stats.refills;
            const Key key = block_key(unsigned(x) >> 6, unsigned(y) >> 6, unsigned(z) >> 6);
            const Byte* p = dir.find(key);
            if (!p) { stats.missing = std::min(stats.missing, key); return 0; }
            origin = {unsigned(x) & ~63u, unsigned(y) & ~63u, unsigned(z) & ~63u};
            limit = {std::min(63u, n.x - 1 - origin.x),
                     std::min(63u, n.y - 1 - origin.y),
                     std::min(63u, n.z - 1 - origin.z)};
            bytes = p;
            dx = x & 63; dy = y & 63; dz = z & 63;
        }
        if (bytes == &empty_marker) return 0;
        return interior(bytes + dz * 4096 + dy * 64 + dx, fx, fy, fz);
    }
};

inline Counts render(const Directory& dir, Shape shape, std::size_t count,
                     const Ray* rays, const Byte* valid, Byte* volume, Byte* support) {
    constexpr int width = 64;
    const auto stripes = std::int64_t((count + width - 1) / width);
    Counts all;
#ifdef _OPENMP
#pragma omp parallel
#endif
    {
        Counts local;
        Cursor cursor;
        // Staging one cache line per plane avoids writing 17 mutually
        // conflicting streams when the plane stride is a multiple of 4096.
        alignas(64) Byte tile[depths][width];
#ifdef _OPENMP
        local.threads = omp_get_num_threads();
        const int grain = int(std::clamp<std::int64_t>(stripes / (8LL * local.threads), 1, 16));
#pragma omp for schedule(dynamic, grain) nowait
#endif
        for (std::int64_t stripe = 0; stripe < stripes; ++stripe) {
            const std::size_t first = std::size_t(stripe) * width;
            const std::size_t length = std::min<std::size_t>(width, count - first);
            for (std::size_t col = 0; col < length; ++col) {
                const std::size_t i = first + col;
                if (!valid[i]) {
                    for (auto& plane : tile) plane[col] = 0;
                    support[i] = 0;
                    continue;
                }
                const auto& r = rays[i];
                const double x = r[0], y = r[1], z = r[2], nx = r[3], ny = r[4], nz = r[5];
                unsigned any = 0;
                for (int d = 0; d < depths; ++d) {
                    const double t = d - 8;
                    const Byte b = cursor.sample(dir, shape, local,
                        x + t * nx, y + t * ny, z + t * nz);
                    tile[d][col] = b;
                    any |= b;
                }
                support[i] = Byte(any != 0);
                local.support += any != 0;
            }
            for (int d = 0; d != depths; ++d)
                std::memcpy(volume + d * count + first, tile[d], length);
        }
#ifdef _OPENMP
#pragma omp critical(raw_control_accumulate)
#endif
        {
            all.support += local.support;
            all.boundary += local.boundary;
            all.refills += local.refills;
            all.missing = std::min(all.missing, local.missing);
            all.threads = local.threads;
        }
    }
    return all;
}
} // namespace direct
