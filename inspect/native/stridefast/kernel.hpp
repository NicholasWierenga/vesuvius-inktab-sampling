// SPDX-License-Identifier: MIT
// AVX2 arithmetic and apron layout adapted from supervisor/simd17/simd17.cpp.
// One immutable volume and a private cursor per worker.
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <immintrin.h>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#if !defined(__AVX2__) || defined(__FAST_MATH__)
# error "Use AVX2 on the build host with -fno-fast-math -ffp-contract=off"
#endif
#if defined(__clang__)
# pragma clang fp contract(off)
#elif defined(__GNUC__)
# pragma GCC push_options
# pragma GCC optimize ("fp-contract=off")
#endif

namespace simdfast {
namespace fs = std::filesystem;
using u8 = std::uint8_t;
using u64 = std::uint64_t;
using Ray = std::array<float,6>;
using std::size_t;
using std::runtime_error;
static_assert(std::endian::native == std::endian::little && sizeof(size_t)==8);
static_assert(std::numeric_limits<float>::is_iec559 && sizeof(Ray)==24);
static_assert(std::numeric_limits<double>::is_iec559 && sizeof(double)==8);
static_assert(sizeof(int)==4);

constexpr int raw_size = 64*64*64;
constexpr int pad = 65;
constexpr int pitch = (pad*pad*pad + 3 + 63) & ~63; // dword gather guard
constexpr int zero_guard = (pad*pad + pad + 4 + 63) & ~63;
// Each index is an XYZ axis mask. The value contains one bit per corner
// whose displacement is a submask of that index.
constexpr unsigned region[8]{1,3,5,15,17,51,85,255};

struct Shape { int x,y,z; };
inline u64 key(int x,int y,int z) {
    return (u64(z)<<32) | (u64(y)<<16) | u64(x);
}
inline int linear(int x,int y,int z) { return x + pad*(y + pad*z); }

struct Block {
    int x,y,z;
    fs::path file; // empty only for explicit fill
    u8* ptr=nullptr;
    unsigned known=0, solid=0;
    std::array<int,8> correction{};
};


// The high neighbor may be at index 4096. Keep all three 16-bit fields.
// A power-of-two table at most half full avoids heap work during queries.
class Directory {
    struct Slot { u64 tag = UINT64_MAX; const Block* ptr = nullptr; };
    std::vector<Slot> slots;
    unsigned shift;
    size_t bucket(u64 tag) const noexcept {
        return (tag * 0x9e3779b97f4a7c15ULL) >> shift;
    }
public:
    explicit Directory(const std::vector<Block>& blocks)
        : slots(std::bit_ceil(std::max<size_t>(2, 2*blocks.size()))),
          shift(64u - unsigned(std::countr_zero(slots.size()))) {
        for (const auto& b:blocks) {
            const u64 tag=key(b.x,b.y,b.z);
            size_t i=bucket(tag);
            while (slots[i].ptr) {
                if (slots[i].tag==tag) throw runtime_error("Duplicate block");
                i=(i+1)&(slots.size()-1);
            }
            slots[i]={tag,&b};
        }
    }
    const Block* lookup(u64 tag) const noexcept {
        size_t i=bucket(tag);
        while (slots[i].ptr && slots[i].tag!=tag) i=(i+1)&(slots.size()-1);
        return slots[i].ptr;
    }
    size_t bytes() const noexcept { return slots.size()*sizeof(Slot); }
};

struct Store {
    Shape extent;
    std::vector<Block> blocks;
    Directory directory;
    size_t stored=0, bytes=0;
    std::unique_ptr<u8[]> arena;

    Store(Shape n, std::vector<Block> entries)
        : extent(n), blocks(std::move(entries)), directory(blocks) {
        if (blocks.size()>6144) throw runtime_error("Block cap");
        for (const auto& b:blocks) stored+=!b.file.empty();
        const size_t guard=(stored && stored<blocks.size()) ? zero_guard : 0;
        bytes=stored*pitch+guard;
        if (bytes>INT32_MAX) throw runtime_error("Gather address range");
        arena=std::make_unique_for_overwrite<u8[]>(bytes);
        if (guard) std::memset(arena.get(),0,guard);
        size_t offset=guard;
        for (auto& b:blocks) if (!b.file.empty()) {
            b.ptr=arena.get()+offset;
            offset+=pitch;
        }
    }

    // One owner per slot. All writes fit in that slot, including the gather guard.
    void pack(const Block& b, const u8* scratch) const noexcept {
        const int nx=std::min(64,extent.x-64*b.x);
        const int ny=std::min(64,extent.y-64*b.y);
        const int nz=std::min(64,extent.z-64*b.z);
        if (nx==64 && ny==64 && nz==64) {
            for (int z=0;z<64;++z) {
                for (int y=0;y<64;++y) {
                    auto* row=b.ptr+linear(0,y,z);
                    std::memcpy(row,scratch+64*(y+64*z),64);
                    row[64]=0;
                }
                std::memset(b.ptr+linear(0,64,z),0,pad);
            }
            std::memset(b.ptr+linear(0,0,64),0,pitch-linear(0,0,64));
            return;
        }
        std::memset(b.ptr,0,pitch);
        for (int z=0;z<nz;++z) for (int y=0;y<ny;++y)
            std::memcpy(b.ptr+linear(0,y,z),scratch+64*(y+64*z),nx);
    }

    const Block* neighbor(const Block& b, int i) const noexcept {
        return directory.lookup(key(b.x+(i&1),b.y+((i>>1)&1),b.z+(i>>2)));
    }

    // Called only after the interior load barrier. Each iteration writes
    // its own apron and metadata. Only immutable interiors and coordinates
    // are read through neighboring block pointers.
    void prepare(Block& b) const noexcept {
        for (int i=0;i<8;++i) if (const auto* neighbor_block=neighbor(b,i)) {
            b.known|=1u<<i;
            const auto& a=*neighbor_block;
            if (!a.ptr) {
                // Every legal global address plus INT32_MIN stays negative.
                b.correction[i]=INT32_MIN;
                continue;
            }
            b.solid|=1u<<i;
            if (!b.ptr) continue;
            b.correction[i]=
                int(a.ptr-arena.get())-linear(64*a.x,64*a.y,64*a.z);
            if (i==0) continue;
            const int dx=(i&1)?64:0, dy=(i&2)?64:0, dz=(i&4)?64:0;
            for (int z=0;z<(dz?1:64);++z) for (int y=0;y<(dy?1:64);++y) {
                u8* dst=b.ptr+linear(dx,dy+y,dz+z);
                const u8* src=a.ptr+linear(0,y,z);
                if (dx) *dst=*src;
                else std::memcpy(dst,src,64);
            }
        }
    }
};

// The only mutable lookup state lives here, once per worker.
struct Volume {
    const Shape extent;
    static constexpr int stride=pad;
    static constexpr bool short_offsets=true; // Store checked every slot.
    const Directory& directory;
    const u8* const base;
    u64 last=UINT64_MAX;
    const Block* previous=nullptr;

    explicit Volume(const Store& store) noexcept
        : extent(store.extent), directory(store.directory), base(store.arena.get()) {}
    const Block* find(int x,int y,int z) const noexcept {
        return directory.lookup(key(x,y,z));
    }
    const Block& get(int x,int y,int z) {
        const u64 tag=key(x,y,z);
        if (tag==last) return *previous;
        const Block* b=directory.lookup(tag);
        if (!b) throw runtime_error("unknown required block z y x = "+std::to_string(z)+" "+
                                    std::to_string(y)+" "+std::to_string(x));
        last=tag;
        previous=b;
        return *b;
    }
};

struct P3 { double x,y,z; };
struct Line {
    double x,y,z,dx,dy,dz;
    explicit Line(const Ray& r):x(r[0]),y(r[1]),z(r[2]),dx(r[3]),dy(r[4]),dz(r[5]) {}
    P3 at(int t) const { return {x+t*dx,y+t*dy,z+t*dz}; }
    P3 low() const { return {x-8*std::abs(dx),y-8*std::abs(dy),z-8*std::abs(dz)}; }
    P3 high() const { return {x+8*std::abs(dx),y+8*std::abs(dy),z+8*std::abs(dz)}; }
};

inline u8 quantize(double a) {
    // Doubling is exact here. The low bit of floor(2*a) is the round bit.
    return u8((int(a+a)+1)>>1);
}
inline double mix(double a,double b,double f) { return (1.0-f)*a + f*b; }
inline u8 blend(const u8* p,int s,double x,double y,double z) {
    const auto plane=[=](const u8* a) {
        return mix(mix(a[0],a[1],x),mix(a[s],a[s+1],x),y);
    };
    return quantize(mix(plane(p),plane(p+s*s),z));
}
template<int S>
inline u8 interior(const u8* p,P3 q) {
    const int i=int(q.x),j=int(q.y),k=int(q.z);
    const int o=(i&63)+S*((j&63)+S*(k&63));
    return blend(p+o,S,q.x-i,q.y-j,q.z-k);
}

// The complete scalar stencil also serves as the fallback for the vector path.
// Guard every axis separately. Multiplying weights to decide whether to load
// would not be a general test of positivity in finite-precision arithmetic.
inline u8 boundary(Volume& v, P3 q) {
    const int x=int(std::floor(q.x)), y=int(std::floor(q.y)), z=int(std::floor(q.z));
    const double a=q.x-x,b=q.y-y,c=q.z-z;
    auto sample=[&](int i,int j,int k)->double {
        if (unsigned(i)>=unsigned(v.extent.x) || unsigned(j)>=unsigned(v.extent.y)
            || unsigned(k)>=unsigned(v.extent.z)) return 0;
        const u8* p=v.get(i>>6,j>>6,k>>6).ptr;
        return p?p[(i&63)+v.stride*((j&63)+v.stride*(k&63))]:0;
    };
    auto row=[&](int j,int k) {
        return mix(a<1?sample(x,j,k):0,a>0?sample(x+1,j,k):0,a);
    };
    auto plane=[&](int k) {
        return mix(b<1?row(y,k):0,b>0?row(y+1,k):0,b);
    };
    return quantize(mix(c<1?plane(z):0,c>0?plane(z+1):0,c));
}
template<int S>
inline u8 point(Volume& v,P3 q) {
    const auto n=v.extent;
    if (q.x<=-1 || q.y<=-1 || q.z<=-1 || q.x>=n.x || q.y>=n.y || q.z>=n.z) return 0;
    if (q.x>=0 && q.y>=0 && q.z>=0 && q.x<n.x-1 && q.y<n.y-1 && q.z<n.z-1) {
        const int i=int(q.x),j=int(q.y),k=int(q.z);
        if ((i&63)!=63 && (j&63)!=63 && (k&63)!=63) {
            const auto* p=v.get(i>>6,j>>6,k>>6).ptr;
            return p?interior<S>(p,q):0;
        }
    }
    return boundary(v,q);
}
template<class F>
inline bool run17(u8* out,size_t step,const Line& r,F sample) {
    int any=0;
    for (int d=0;d<17;++d) {
        u8 a=sample(r.at(d-8));
        out[d*step]=a;
        any|=a;
    }
    return any!=0;
}
template<int S>
bool direct(Volume& v,const Line& r,u8* out,size_t step) {
    return run17(out,step,r,[&](P3 p){ return point<S>(v,p); });
}
inline bool outside(P3 a,P3 b,Shape n) {
    return b.x<=-1 || b.y<=-1 || b.z<=-1 || a.x>=n.x || a.y>=n.y || a.z>=n.z;
}
using F4=__m256d;
using I4=__m128i;
inline F4 row4(const u8* p,I4 offset,F4 left,F4 right) {
    // Only the first two little-endian bytes of each gather lane matter.
    I4 w=_mm_i32gather_epi32(reinterpret_cast<const int*>(p),offset,1);
    const I4 lo=_mm_setr_epi8(0,-1,-1,-1,4,-1,-1,-1,8,-1,-1,-1,12,-1,-1,-1);
    const I4 hi=_mm_setr_epi8(1,-1,-1,-1,5,-1,-1,-1,9,-1,-1,-1,13,-1,-1,-1);
    F4 a=_mm256_cvtepi32_pd(_mm_shuffle_epi8(w,lo));
    F4 b=_mm256_cvtepi32_pd(_mm_shuffle_epi8(w,hi));
    return _mm256_add_pd(_mm256_mul_pd(left,a),_mm256_mul_pd(right,b));
}
inline F4 blend4(F4 a,F4 b,F4 f) {
    const F4 g=_mm256_sub_pd(_mm256_set1_pd(1),f);
    return _mm256_add_pd(_mm256_mul_pd(g,a),_mm256_mul_pd(f,b));
}
inline I4 add_stride(I4 a,I4 b) {
    return _mm_add_epi32(a,_mm_add_epi32(b,_mm_slli_epi32(b,6))); // a+65*b
}
struct Batch {
    F4 x,y,z,dx,dy,dz;
    explicit Batch(const Ray* r) {
        auto a=_mm_loadu_ps(r[0].data()), b=_mm_loadu_ps(r[1].data());
        auto c=_mm_loadu_ps(r[2].data()), d=_mm_loadu_ps(r[3].data());
        _MM_TRANSPOSE4_PS(a,b,c,d);
        x=_mm256_cvtps_pd(a); y=_mm256_cvtps_pd(b);
        z=_mm256_cvtps_pd(c); dx=_mm256_cvtps_pd(d);
        dy=_mm256_setr_pd(r[0][4],r[1][4],r[2][4],r[3][4]);
        dz=_mm256_setr_pd(r[0][5],r[1][5],r[2][5],r[3][5]);
    }
    static F4 margin(F4 d) {
        return _mm256_mul_pd(_mm256_andnot_pd(_mm256_set1_pd(-0.0),d),_mm256_set1_pd(8));
    }
    static double lo(F4 p,F4 d) {
        auto v=_mm256_sub_pd(p,margin(d));
        auto t=_mm_min_pd(_mm256_castpd256_pd128(v),_mm256_extractf128_pd(v,1));
        return _mm_cvtsd_f64(_mm_min_sd(t,_mm_unpackhi_pd(t,t)));
    }
    static double hi(F4 p,F4 d) {
        auto v=_mm256_add_pd(p,margin(d));
        auto t=_mm_max_pd(_mm256_castpd256_pd128(v),_mm256_extractf128_pd(v,1));
        return _mm_cvtsd_f64(_mm_max_sd(t,_mm_unpackhi_pd(t,t)));
    }
    P3 low() const { return {lo(x,dx),lo(y,dy),lo(z,dz)}; }
    P3 high() const { return {hi(x,dx),hi(y,dy),hi(z,dz)}; }
};
inline void store4(u8* p,I4 values) {
    auto mask=_mm_setr_epi8(0,4,8,12,0,0,0,0,0,0,0,0,0,0,0,0);
    int word=_mm_cvtsi128_si32(_mm_shuffle_epi8(values,mask));
    std::memcpy(p,&word,4);
}
template<bool Cross>
struct Kernel {
    const u8* base;
    const Block& anchor;
    inline int center_offset(int x,int y,int z) const {
        int addr=linear(x,y,z);
        if constexpr (Cross) {
            const int i=((x>>6)-anchor.x)+2*((y>>6)-anchor.y)+4*((z>>6)-anchor.z);
            return std::max(0,addr+anchor.correction[i]);
        } else {
            return addr-linear(64*anchor.x,64*anchor.y,64*anchor.z);
        }
    }
    inline I4 locate(I4 x,I4 y,I4 z) const {
        I4 addr=add_stride(x,add_stride(y,z));
        if constexpr (Cross) {
            // XOR block parity with the anchor to get its corner number.
            const I4 b=_mm_set1_epi32(64);
            int parity=(anchor.x&1)|((anchor.y&1)<<1)|((anchor.z&1)<<2);
            I4 i=_mm_or_si128(_mm_and_si128(x,b),
                _mm_or_si128(_mm_slli_epi32(_mm_and_si128(y,b),1),
                             _mm_slli_epi32(_mm_and_si128(z,b),2)));
            i=_mm_xor_si128(_mm_srli_epi32(i,6),_mm_set1_epi32(parity));
            auto tab=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(anchor.correction.data()));
            auto off=_mm256_permutevar8x32_epi32(tab,_mm256_castsi128_si256(i));
            auto absolute=_mm_add_epi32(addr,_mm256_castsi256_si128(off));
            return _mm_max_epi32(absolute,_mm_setzero_si128());
        } else {
            int off=linear(64*anchor.x,64*anchor.y,64*anchor.z);
            return _mm_sub_epi32(addr,_mm_set1_epi32(off));
        }
    }
    inline I4 interpolate(F4 px,F4 py,F4 pz) const {
        I4 i=_mm256_cvttpd_epi32(px), j=_mm256_cvttpd_epi32(py), k=_mm256_cvttpd_epi32(pz);
        F4 x=_mm256_sub_pd(px,_mm256_cvtepi32_pd(i));
        F4 y=_mm256_sub_pd(py,_mm256_cvtepi32_pd(j));
        F4 z=_mm256_sub_pd(pz,_mm256_cvtepi32_pd(k));
        F4 left=_mm256_sub_pd(_mm256_set1_pd(1),x);
        I4 offset=locate(i,j,k);
        auto plane=[&](const u8* p) {
            return blend4(row4(p,offset,left,x),row4(p+pad,offset,left,x),y);
        };
        F4 f=blend4(plane(base),plane(base+pad*pad),z);
        I4 twice=_mm256_cvttpd_epi32(_mm256_add_pd(f,f));
        return _mm_srli_epi32(_mm_add_epi32(twice,_mm_set1_epi32(1)),1);
    }
    int run(const Batch& r,u8* out,size_t step,u8* mask) const {
        I4 any=_mm_setzero_si128();
        for (int d=0;d<17;++d) {
            const F4 t=_mm256_set1_pd(d-8);
            auto at=[&](F4 p,F4 n){ return _mm256_add_pd(p,_mm256_mul_pd(t,n)); };
            I4 bytes=interpolate(at(r.x,r.dx),at(r.y,r.dy),at(r.z,r.dz));
            store4(out+d*step,bytes);
            any=_mm_or_si128(any,bytes);
        }
        I4 live=_mm_cmpgt_epi32(any,_mm_setzero_si128());
        store4(mask,_mm_srli_epi32(live,31));
        return std::popcount(unsigned(_mm_movemask_ps(_mm_castsi128_ps(live))));
    }
    bool run(const Line& r,u8* out,size_t step) const {
        const int i=int(r.x),j=int(r.y),k=int(r.z);
        const u8 mid=blend(base+center_offset(i,j,k),pad,r.x-i,r.y-j,r.z-k);
        out[8*step]=mid;
        auto four=[&](F4 t) {
            auto coord=[&](double p,double n) {
                return _mm256_add_pd(_mm256_set1_pd(p),_mm256_mul_pd(t,_mm256_set1_pd(n)));
            };
            return interpolate(coord(r.x,r.dx),coord(r.y,r.dy),coord(r.z,r.dz));
        };
        I4 a=four(_mm256_setr_pd(-8,-7,-6,-5));
        I4 b=four(_mm256_setr_pd(-4,-3,-2,-1));
        I4 c=four(_mm256_setr_pd(1,2,3,4));
        I4 d=four(_mm256_setr_pd(5,6,7,8));
        auto write=[&](int pos,I4 q) {
            out[pos*step]=u8(_mm_extract_epi8(q,0));
            out[(pos+1)*step]=u8(_mm_extract_epi8(q,4));
            out[(pos+2)*step]=u8(_mm_extract_epi8(q,8));
            out[(pos+3)*step]=u8(_mm_extract_epi8(q,12));
        };
        write(0,a); write(4,b); write(9,c); write(13,d);
        I4 any=_mm_or_si128(_mm_or_si128(a,b),_mm_or_si128(c,d));
        return mid || !_mm_testz_si128(any,any);
    }
};
// Return the count of supported sites, or -1 if the packet needs splitting.
// A packet holds either four adjacent chart sites or depths of one site.
template<class T,class... Args>
int packet(Volume& v,const T& r,u8* out,size_t step,Args... args) {
    const P3 a=r.low(),b=r.high();
    const auto n=v.extent;
    if (outside(a,b,n)) return 0;
    if (a.x<0 || a.y<0 || a.z<0 || b.x>=n.x || b.y>=n.y || b.z>=n.z)
        return -1;
    const int x=int(a.x)>>6,y=int(a.y)>>6,z=int(a.z)>>6;
    if (b.x>64*x+127 || b.y>64*y+127 || b.z>64*z+127)
        return -1;
    // The bounding box can contain keys never visited by the diagonal ray.
    // A failed proof switches evaluation method. It cannot imply missing data.
    const int bits=(b.x>64*x+63) | ((b.y>64*y+63)<<1) | ((b.z>64*z+63)<<2);
    const Block* p=bits?v.find(x,y,z):&v.get(x,y,z);
    const unsigned needed=region[bits];
    if (!p || (p->known&needed)!=needed) return -1;
    if (!(p->solid&needed)) return 0;
    if (p->ptr && b.x<64*x+64 && b.y<64*y+64 && b.z<64*z+64)
        return Kernel<false>{p->ptr,*p}.run(r,out,step,args...);
    if (!v.short_offsets) return -1;
    unsigned present=p->solid&needed;
    if (present!=needed) {
        // A zero floor block can use one shared all-zero stencil only if
        // none of its positive-side neighbors in the box contain data.
        // Take the downward closure along X, Y, Z and check for holes.
        unsigned below=present | ((present>>1)&0x55u);
        below|=(below>>2)&0x33u;
        below|=below>>4;
        if (below!=present) return -1;
    }
    return Kernel<true>{v.base,*p}.run(r,out,step,args...);
}
inline bool fast(Volume& v,const Line& r,u8* out,size_t step) {
    const int result=packet(v,r,out,step);
    return result<0?direct<pad>(v,r,out,step):result!=0;
}

} // namespace simdfast
#if defined(__GNUC__) && !defined(__clang__)
# pragma GCC pop_options
#endif
