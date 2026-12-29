// SPDX-License-Identifier: MIT
// Private SK20-to-ITD1 composition. Choose the renderer at build time.
// Both use the exact same projection, publication and verification interfaces.
#include "intake.hpp"
#include "fuse.hpp"
#include "seal.hpp"
#include "publish.hpp"
#include <charconv>
#include <chrono>
#include <exception>
#include <fcntl.h>
#include <iostream>
#include <memory>
#include <string_view>
#include <type_traits>
#include <utility>
#include <unistd.h>

#ifndef STRIDEFAST_DIRECT
#define STRIDEFAST_DIRECT 0
#endif
#if STRIDEFAST_DIRECT != 0 && STRIDEFAST_DIRECT != 1
#error "STRIDEFAST_DIRECT must be 0 or 1"
#endif

namespace {
using std::runtime_error;
using std::size_t;
constexpr int max_workers=4;
static_assert(std::is_same_v<direct::Ray,simdfast::Ray>);

using direct::Byte;
using direct::Ray;
using Clock = std::chrono::steady_clock;
using Time = Clock::time_point;
auto elapsed(Time from, Time to) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(to-from).count();
}
unsigned positive(const char* text, unsigned cap) {
    const char* end=text+std::strlen(text);
    unsigned value=0;
    const auto parsed=std::from_chars(text,end,value);
    if (parsed.ec!=std::errc{} || parsed.ptr!=end || !value || value>cap)
        throw std::invalid_argument("invalid positive integer argument");
    return value;
}

// A failed diagnostic leaves its partial private files for the supervisor.
// It never creates an ITD1 result. No output can replace an earlier file.
class Sink {
    int fd_;
public:
    explicit Sink(const char* dest)
        : fd_(::open(dest,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600)) {
        if (fd_<0) throw std::runtime_error("cannot create diagnostic");
    }
    ~Sink() { if (fd_>=0) ::close(fd_); }
    Sink(const Sink&)=delete;
    Sink& operator=(const Sink&)=delete;
    void append(const void* address, std::size_t size) {
        const auto* p=static_cast<const Byte*>(address);
        while (size) {
            const auto n=::write(fd_,p,size);
            if (n<0 && errno==EINTR) continue;
            if (n<=0) throw std::runtime_error("diagnostic write");
            p+=n;
            size-=std::size_t(n);
        }
    }
    void finish() {
        const int fd=std::exchange(fd_,-1);
        if (::close(fd)) throw std::runtime_error("diagnostic close");
    }
};

void diagnostic(char** arg) {
    const auto k=streamfast::read_knots(arg[2]);
    const auto pose=streamfast::projection(k);
    Sink rays(arg[3]), mask(arg[4]);
    std::vector<Ray> line(k.width);
    std::vector<Byte> valid(k.width);
    std::size_t geometry=0;
    for (unsigned y=0; y<k.height; ++y) {
        for (unsigned x=0; x<k.width; ++x) {
            valid[x]=Byte(pose.ray(x,k.y+y,line[x]));
            if (valid[x] && !direct::valid_ray(line[x]))
                throw std::runtime_error("invalid active diagnostic ray");
            geometry+=valid[x];
        }
        rays.append(line.data(),sizeof(Ray)*line.size());
        mask.append(valid.data(),valid.size());
    }
    rays.finish();
    mask.finish();
    std::cout << "{\"mode\":\"rays\",\"complete\":true,\"width\":" << k.width
              << ",\"height\":" << k.height << ",\"x\":" << k.x << ",\"y\":" << k.y
              << ",\"geometry\":" << geometry << "}\n";
}

template<class Work>
void parallel(int threads, int tasks, int grain, const Work& work) {
    std::exception_ptr errors[max_workers];
    int actual=0;
    #pragma omp parallel num_threads(threads)
    {
        const int t=omp_get_thread_num();
        if (t==0) actual=omp_get_num_threads();
        const bool admitted=omp_get_num_threads()==threads && streamfast::ieee();
        bool failed=false;
        #pragma omp for schedule(dynamic, grain)
        for (int i=0; i<tasks; ++i) {
            if (admitted && !failed) {
                try { work(t,i); }
                catch (...) {
                    errors[t]=std::current_exception();
                    failed=true;
                }
            }
        }
        if (!admitted) {
            // A nonparticipating worker still reaches each required barrier.
            try { throw runtime_error("Unexpected OpenMP team or arithmetic mode"); }
            catch (...) { errors[t]=std::current_exception(); }
        }
    }
    if (actual!=threads) throw runtime_error("OpenMP team size mismatch");
    for (const auto& error:errors) if (error) std::rethrow_exception(error);
}

struct Counts {
    size_t active=0, supported=0;
    size_t batched=0, single_cube=0, boundary=0;
};

#if STRIDEFAST_DIRECT

constexpr auto backend="direct";

// Give the direct control the same concurrent reader without forcing it to
// repack cubes. The original fused direct kernel needs only the raw payload.
struct Store {
    direct::Shape extent;
    std::vector<simdfast::Block> blocks;
    direct::Directory directory;
    size_t stored=0, bytes=0;
    std::unique_ptr<Byte[]> payload;

    Store(simdfast::Shape shape, std::vector<simdfast::Block> table)
        : extent{unsigned(shape.x),unsigned(shape.y),unsigned(shape.z)},
          blocks(std::move(table)), directory(blocks.size()) {
        for (const auto& b:blocks) stored+=!b.file.empty();
        bytes=stored*direct::cube_bytes;
        payload=std::make_unique_for_overwrite<Byte[]>(bytes);
        auto* next=payload.get();
        for (auto& b:blocks) {
            if (!b.file.empty()) {
                b.ptr=next;
                next+=direct::cube_bytes;
            }
            directory.add(direct::block_key(b.x,b.y,b.z),b.ptr ? b.ptr : &direct::empty_marker);
        }
    }
};

void load_blocks(Store& store, int root, int threads) {
    if (!store.stored) return;
    parallel(threads,int(store.blocks.size()),1,[&](int,int i) {
        const auto& b=store.blocks[i];
        if (b.ptr) simdfast::read_cube(root,b,b.ptr);
    });
}

Counts compute(const streamfast::Knots& k, const streamfast::Projection& pose,
               const Store& store, Byte* valid, Byte* support, Byte* planes,
               int threads) {
    const auto out=streamfast::render(k,pose,store.directory,store.extent,
                                     valid,support,planes,threads);
    return {out.active,out.counters.support,0,out.single_cube,out.counters.boundary};
}

#else

constexpr auto backend="avx2";
using Store=simdfast::Store;
// Keep the manifest directory descriptor alive until all workers have joined.
// The arena has final slot addresses before any byte is loaded.
void load_blocks(Store& input, int dir, int threads) {
    if (!input.stored) return;
    auto scratch=std::make_unique_for_overwrite<Byte[]>(size_t(threads)*simdfast::raw_size);
    parallel(threads, int(input.blocks.size()), 1, [&](int t,int i) {
        const auto& b=input.blocks[i];
        if (b.ptr) {
            Byte* data=scratch.get()+size_t(t)*simdfast::raw_size;
            simdfast::read_cube(dir,b,data);
            input.pack(b,data);
        }
    });
}

// Project and consume a short contiguous tile before advancing. Ray is an
// array of six binary32 components. AVX2 widens only those stored values.
struct alignas(64) Worker {
    static constexpr unsigned span=128;
    simdfast::Volume cursor;
    Counts counts{};
    explicit Worker(const Store& store) : cursor(store) {}

    void row(const streamfast::Knots& k, const streamfast::Projection& pose,
             Byte* valid, Byte* support, Byte* planes, unsigned row_index) {
        const auto area=size_t(k.width)*k.height;
        const size_t line=size_t(row_index)*k.width;
        const unsigned y=k.y+row_index;
        alignas(64) Ray rays[span];
        for (unsigned first=0; first<k.width; first+=span) {
            const unsigned n=std::min(span,k.width-first);
            const size_t base=line+first;
            Byte* const flags=valid+base;
            unsigned live=0;
            for (unsigned j=0; j<n; ++j) {
                const bool present=pose.ray(first+j,y,rays[j]);
                if (present && !direct::valid_ray(rays[j]))
                    throw runtime_error("Invalid active projected ray");
                flags[j]=Byte(present);
                live+=present;
            }
            counts.active+=live;
            // A proven empty packet or hole can skip every store. Clearing
            // this worker-owned tile keeps those sites zero on every reuse.
            alignas(64) Byte local[18*span]{};
            auto* const mask=local+17*span;
            const bool dense=live==n;
            if (live) for (unsigned j=0; j<n; ++j) {
                if (!dense && !flags[j]) continue;
                if (j+4<=n && (dense || (flags[j+1] && flags[j+2] && flags[j+3]))) {
                    const int hit=simdfast::packet(cursor,simdfast::Batch(rays+j),
                                                   local+j,span,mask+j);
                    if (hit>=0) {
                        counts.supported+=size_t(hit);
                        counts.batched+=4;
                        j+=3;
                        continue;
                    }
                }
                mask[j]=simdfast::fast(cursor,simdfast::Line(rays[j]),local+j,span);
                counts.supported+=mask[j];
            }
            for (size_t d=0; d<17; ++d)
                std::memcpy(planes+d*area+base,local+d*span,n);
            std::memcpy(support+base,mask,n);
        }
    }
};

Counts compute(const streamfast::Knots& k, const streamfast::Projection& pose,
               const Store& store, Byte* valid, Byte* support, Byte* planes,
               int threads) {
    std::vector<Worker> team;
    team.reserve(threads);
    for (int t=0; t<threads; ++t) team.emplace_back(store);
    parallel(threads,int(k.height),4,[&](int t,int row) {
        team[t].row(k,pose,valid,support,planes,unsigned(row));
    });
    Counts out;
    for (const auto& w:team) {
        out.active+=w.counts.active;
        out.supported+=w.counts.supported;
        out.batched+=w.counts.batched;
    }
    return out;
}
#endif

// Recheck the final packet planes in an independent traversal, including
// validity and supported counts. Read only after all rendering has joined.
void verify(const Byte* valid, const Byte* support, const Byte* volume,
            size_t n, const Counts& expected, int threads) {
    constexpr size_t chunk=4096;
    Counts summary[max_workers]{};
    parallel(threads,int((n+chunk-1)/chunk),4,[&](int t,int j) {
        const size_t pos=size_t(j)*chunk, length=std::min(n-pos,chunk);
        alignas(64) Byte any[chunk]{};
        for (size_t d=0; d<17; ++d) {
            const auto* plane=volume+d*n+pos;
            for (size_t i=0; i<length; ++i) any[i]|=plane[i];
        }
        size_t active=0, covered=0;
        unsigned bad=0;
        for (size_t i=0; i<length; ++i) {
            const unsigned g=valid[pos+i], s=support[pos+i];
            bad|=unsigned(g>1) | unsigned(s>g) | unsigned(s!=unsigned(any[i]!=0));
            active+=g;
            covered+=s;
        }
        if (bad) throw runtime_error("Support or validity mismatch");
        summary[t].active+=active;
        summary[t].supported+=covered;
    });
    size_t active=0, covered=0;
    for (const auto& local:summary) {
        active+=local.active;
        covered+=local.supported;
    }
    if (expected.active!=active || expected.supported!=covered)
        throw runtime_error("Rendered count mismatch");
}

void render(char** arg, Time start) {
    const simdfast::Shape shape{int(positive(arg[4],262144)),int(positive(arg[3],262144)),
                                int(positive(arg[2],262144))};
    const int workers=int(positive(arg[8],max_workers));
    const auto k=streamfast::read_knots(arg[5]);
    const auto grid=Clock::now();

    nativeview::intake::Input root;
    Store store(shape,simdfast::parse(arg[6],shape,root));
    load_blocks(store,root.get(),workers);
    const auto loaded=Clock::now();
#if !STRIDEFAST_DIRECT
    // The load join precedes all high-face writes. No ray is sampled before
    // the apron join. Every interior and all slot addresses are immutable.
    parallel(workers,int(store.blocks.size()),4,[&](int,int i) {
        store.prepare(store.blocks[i]);
    });
#endif
    const auto sites=size_t(k.width)*k.height;
    const auto length=32+18*sites;
    auto packet=std::make_unique_for_overwrite<Byte[]>(length);
    auto valid=std::make_unique_for_overwrite<Byte[]>(sites);
    auto* support=packet.get()+32;
    auto* volume=support+sites;
    const auto pose=streamfast::projection(k);
    const auto ready=Clock::now();

    const Counts out=compute(k,pose,store,valid.get(),support,volume,workers);
    const auto sampled=Clock::now();
    verify(valid.get(),support,volume,sites,out,workers);
    const auto vc=simdfast::itd_crc::body(valid.get(),std::uint32_t(sites),0,workers);
    simdfast::seal(packet.get(),k.width,k.height,k.x,k.y,unsigned(out.supported),workers);
    std::uint32_t crc=0;
    std::memcpy(&crc,packet.get()+28,4);
    const auto sealed=Clock::now();
    nativeview::publish(arg[7],packet.get(),length);
    const auto done=Clock::now();
    std::cout << "{\"format\":\"ITD1\",\"mode\":\"fused\",\"complete\":true,\"verified\":true"
              << ",\"backend\":\"" << backend << "\""
              << ",\"width\":" << k.width << ",\"height\":" << k.height
              << ",\"x\":" << k.x << ",\"y\":" << k.y
              << ",\"sign\":1,\"step\":20,\"shift\":0,\"depth\":17"
              << ",\"threads\":" << workers << ",\"sites\":" << sites
              << ",\"active\":" << out.active << ",\"supported\":" << out.supported
#if STRIDEFAST_DIRECT
              << ",\"singleCubeRays\":" << out.single_cube
              << ",\"boundarySamples\":" << out.boundary
#else
              << ",\"packetSites\":" << out.batched
              << ",\"individualSites\":" << out.active-out.batched
#endif
              << ",\"blocks\":" << store.blocks.size() << ",\"stored\":" << store.stored
              << ",\"zeroBlocks\":" << store.blocks.size()-store.stored
              << ",\"blockBytes\":" << store.stored*direct::cube_bytes
              << ",\"arenaBytes\":" << store.bytes
              << ",\"directoryBytes\":" << store.directory.bytes()
              << ",\"knotBytes\":" << 64+k.data.size()*sizeof(Ray)
              << ",\"outputBytes\":" << length << ",\"crc32\":" << crc
              << ",\"validityCrc32\":" << vc
              << ",\"knotsNs\":" << elapsed(start,grid)
              << ",\"blocksNs\":" << elapsed(grid,loaded)
              << ",\"loadNs\":" << elapsed(start,loaded)
              << ",\"prepareNs\":" << elapsed(loaded,ready)
              << ",\"sampleNs\":" << elapsed(ready,sampled)
              << ",\"sealNs\":" << elapsed(sampled,sealed)
              << ",\"publishNs\":" << elapsed(sealed,done)
              << ",\"totalNs\":" << elapsed(start,done) << "}\n";
}
}

int main(int argc,char** argv) {
    const auto start=Clock::now();
    try {
        if (!streamfast::ieee()) throw std::runtime_error("unexpected FP mode");
        if (argc==9 && std::string_view(argv[1])=="render") render(argv,start);
        else if (argc==5 && std::string_view(argv[1])=="rays") diagnostic(argv);
        else throw std::invalid_argument(
            "render Z Y X GRID BLOCKS OUT.itd THREADS | rays GRID RAYS.f32 VALID.u8");
        if (!std::cout.flush()) throw std::runtime_error("completion report failed");
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "stridefast: " << e.what() << '\n';
        return 2;
    }
}
