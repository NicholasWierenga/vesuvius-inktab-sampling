// SPDX-License-Identifier: MIT
// Generated-only Linux intake. Bind one trusted writer to the child's stdin.
#pragma once
#include "intake.hpp"
#include "knots.hpp"
#include "seal.hpp"
#include <array>
#include <cerrno>
#include <cstring>
#include <memory>
#include <sys/stat.h>
#include <type_traits>
#include <unistd.h>

namespace scratchless {
class Pipe {
    using Byte = direct::Byte;
    using Word = std::uint32_t;
    using Row = std::array<std::uint16_t, 4>;
    using Head = std::array<Word, 9>;
    static_assert(sizeof(Row)==8 && sizeof(Head)==36 && direct::cube_bytes==262144);
    Word crc = 0;
    simdfast::Shape shape;

    static void check(bool ok) {
        if (!ok) throw std::runtime_error("invalid or incomplete donor pipe");
    }
    static ssize_t take(Byte* p, std::size_t size) {
        ssize_t n;
        do { n = ::read(STDIN_FILENO, p, size); } while (n<0 && errno==EINTR);
        return n;
    }
    void exact(void* dst, Word size) {
        auto* p = static_cast<Byte*>(dst);
        for (Word used=0; used<size;) {
            const auto got = take(p+used, size-used);
            check(got>0);
            used += Word(got);
        }
        crc = simdfast::itd_crc::checksum(p, size, crc);
    }
    void edge(const simdfast::Block& b, const Byte* p) const {
        const int nx=std::min(64, shape.x-64*b.x), ny=std::min(64, shape.y-64*b.y);
        const int nz=std::min(64, shape.z-64*b.z);
        if (nx==64 && ny==64 && nz==64) return;
        for (int z=0; z<64; ++z) for (int y=0; y<64; ++y) {
            const Byte* row = p + 64*(y+64*z);
            const int keep = (z<nz && y<ny) ? nx : 0;
            check(std::all_of(row+keep, row+64, [](Byte v){ return !v; }));
        }
    }
public:
    explicit Pipe(simdfast::Shape s) : shape(s) {
        struct stat st{};
        check(::fstat(STDIN_FILENO, &st)==0 && S_ISFIFO(st.st_mode));
    }
    std::vector<simdfast::Block> declarations(const streamfast::Knots& k) {
        Head h{};
        exact(h.data(), sizeof(h));
        check(!std::memcmp(h.data(),"IBP1",4) && h[1]==Word(shape.z) &&
              h[2]==Word(shape.y) && h[3]==Word(shape.x) && h[4]==k.x &&
              h[5]==k.y && h[6]==k.width && h[7]==k.height && h[8]<=6144);
        std::vector<Row> table(h[8]);
        if (!table.empty()) exact(table.data(), Word(sizeof(Row)*table.size()));
        std::vector<simdfast::Block> blocks;
        blocks.reserve(table.size());
        direct::Key previous=0;
        for (const auto& [z,y,x,stored] : table) {
            check(z*64<shape.z && y*64<shape.y && x*64<shape.x && stored<=1);
            const auto key = direct::block_key(x,y,z);
            check(blocks.empty() || key>previous);
            previous=key;
            auto& b=blocks.emplace_back();
            b.x=x; b.y=y; b.z=z;
            if (stored) b.file="pipe";  // Existing Store allocates by !file.empty().
        }
        return blocks;
    }

    template<class Store>
    void load(Store& store) {
        constexpr bool padded = std::is_same_v<Store,simdfast::Store>;
        std::unique_ptr<Byte[]> scratch;
        if constexpr (padded) {
            if (store.stored)
                scratch=std::make_unique_for_overwrite<Byte[]>(direct::cube_bytes);
        }
        std::vector<Byte> seen(store.blocks.size());
        for (std::size_t j=0; j<store.stored; ++j) {
            Word i{};
            exact(&i, sizeof(i));
            check(i<seen.size() && !seen[i] && store.blocks[i].ptr);
            seen[i]=1;
            const auto& b=store.blocks[i];
            Byte* p = padded ? scratch.get() : b.ptr;
            exact(p, direct::cube_bytes);
            edge(b,p);
            if constexpr (padded) store.pack(b,p);
        }
        // Exactly 'stored' distinct non-fill ordinals implies complete coverage.
        const Word expected=crc;
        std::array<Word,2> end{};
        exact(end.data(), 8);
        Byte extra;
        check(!std::memcmp(end.data(),"DONE",4) && end[1]==expected && take(&extra,1)==0);
    }
};
} // namespace scratchless
