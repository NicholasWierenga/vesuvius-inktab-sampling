// SPDX-License-Identifier: MIT
// Read-only Linux verifier for a completed ITD1 file.
#include "mapped.hpp"
#include "verify.hpp"
#include <charconv>
#include <cstring>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <system_error>

namespace {
using u32 = std::uint32_t;
constexpr auto usage = "usage: equal FILE [--native X Y | --expect WIDTH HEIGHT X Y SIGN SHIFT]"
                       " [--supported COUNT] [--compare RAW MASK]\n";

struct Options {
    const char* file;
    std::optional<itd::Registration> expected;
    std::optional<u32> supported;
    const char* raw = nullptr;
    const char* mask = nullptr;
};

template<class T>
T decimal(std::string_view s) {
    if (s.starts_with('+')) {
        s.remove_prefix(1);
        if (s.starts_with('-')) throw std::invalid_argument("invalid decimal");
    }
    T value{};
    const auto end = s.data() + s.size();
    const auto parsed = std::from_chars(s.data(), end, value);
    if (parsed.ec != std::errc{} || parsed.ptr != end)
        throw std::invalid_argument("expected a decimal integer");
    return value;
}

Options parse(int argc, char** argv) {
    int i = 1;
    auto next = [&]() {
        if (i >= argc || !argv[i][0]) throw std::invalid_argument("missing argument");
        return argv[i++];
    };
    Options opts{};
    opts.file = next();
    while (i < argc) {
        const std::string_view option = next();
        if (option == "--native" && !opts.expected) {
            opts.expected = itd::Registration{1536, 1536, decimal<u32>(next()),
                                               decimal<u32>(next()), 1, 0};
        } else if (option == "--expect" && !opts.expected) {
            opts.expected = itd::Registration{decimal<u32>(next()), decimal<u32>(next()),
                                               decimal<u32>(next()), decimal<u32>(next()),
                                               decimal<int>(next()), decimal<int>(next())};
        } else if (option == "--supported" && !opts.supported) {
            opts.supported = decimal<u32>(next());
        } else if (option == "--compare" && !opts.raw) {
            opts.raw = next();
            opts.mask = next();
        } else {
            throw std::invalid_argument("unknown, conflicting or repeated option");
        }
    }
    if (opts.expected && !itd::valid(*opts.expected))
        throw std::invalid_argument("registration outside ITD1 limits");
    return opts;
}

void compare_file(const char* path, std::span<const std::uint8_t> expected) {
    itd::Mapped original(path, expected.size(), expected.size());
    if (std::memcmp(original.bytes().data(), expected.data(), expected.size()) != 0)
        throw std::runtime_error("source bytes differ from deck");
    original.finish();
}

void print_report(const itd::Report& r, const Options& opts) {
    std::cout << R"({"format":"ITD1","verified":true,"width":)" << r.width
              << R"(,"height":)" << r.height
              << R"(,"x":)" << r.x << R"(,"y":)" << r.y
              << R"(,"sign":)" << r.sign << R"(,"shift":)" << r.shift
              << R"(,"sites":)" << r.sites()
              << R"(,"supported":)" << r.counts.supported
              << R"(,"unsupported":)" << r.sites() - r.counts.supported
              << R"(,"bytes":)" << r.raw_offset() + r.raw_bytes()
              << R"(,"raw_offset":)" << r.raw_offset()
              << R"(,"raw_bytes":)" << r.raw_bytes()
              << R"(,"registration_compared":)" << (opts.expected ? "true" : "false")
              << R"(,"source_compared":)" << (opts.raw ? "true" : "false")
              << R"(,"nonzero":[)";
    for (std::size_t i = 0; i < r.counts.nonzero.size(); ++i) {
        if (i != 0) std::cout << ',';
        std::cout << r.counts.nonzero[i];
    }
    std::cout << "]}\n" << std::flush;
    if (!std::cout) throw std::runtime_error("cannot complete report");
}
} // namespace

int main(int argc, char** argv) try {
    if (argc == 2 && std::string_view(argv[1]) == "--help") {
        std::cout << usage;
        return 0;
    }
    const auto opts = parse(argc, argv);
    itd::Mapped deck(opts.file, itd::min_bytes, itd::max_bytes);
    const auto r = itd::verify(deck.bytes(), opts.expected ? &*opts.expected : nullptr);
    if (opts.supported && *opts.supported != r.counts.supported)
        throw std::runtime_error("unexpected supported count");
    if (opts.raw) {
        compare_file(opts.raw, deck.bytes().subspan(r.raw_offset()));
        compare_file(opts.mask, deck.bytes().subspan(32, r.sites()));
    }
    deck.finish();
    print_report(r, opts);
    return 0;
} catch (const std::invalid_argument& e) {
    std::cerr << e.what() << '\n' << usage;
    return 2;
} catch (const std::exception& e) {
    std::cerr << "verification failed: " << e.what() << '\n';
    return 1;
}
