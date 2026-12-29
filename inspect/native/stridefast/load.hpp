// Linux, little endian. Inputs are trusted, stationary local files.
#pragma once
#include "sampler.hpp"

#include <cerrno>
#include <charconv>
#include <filesystem>
#include <map>
#include <memory>
#include <sstream>
#include <string>
#include <system_error>
#include <type_traits>
#include <utility>

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace nativeview {
namespace intake {
using Path = std::filesystem::path;

// Walk directory descriptors so O_NOFOLLOW applies to every component.
// Keep the manifest directory open while loading its relative entries.
class Input {
    int fd = -1;
public:
    Input() = default;
    Input(const Input&) = delete;
    Input& operator=(const Input&) = delete;
    ~Input() { if (fd >= 0) ::close(fd); }
    int get() const { return fd; }

    void open(int base, const Path& path, bool directory = false) {
        if (path.empty() || path.native().find('\0') != std::string::npos)
            throw std::runtime_error("Empty or malformed input path");
        for (auto it = path.begin(); it != path.end();) {
            const auto component = *it++;
            if (component == "..") throw std::runtime_error("Parent traversal in input path");
            const int flags = O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY
                | ((directory || it != path.end()) ? O_DIRECTORY : 0);
            const int next = ::openat(base, component.c_str(), flags);
            if (next < 0) throw std::system_error(errno, std::generic_category(), "Open input");
            if (fd >= 0) ::close(fd);
            fd = base = next;
        }
    }

    std::size_t length() const {
        struct stat st{};
        if (::fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size < 0)
            throw std::runtime_error("Expected a regular input file");
        return static_cast<std::size_t>(st.st_size);
    }

    void read_all(void* out, std::size_t bytes) const {
        auto p = static_cast<unsigned char*>(out);
        while (bytes) {
            const auto got = ::read(fd, p, std::min<std::size_t>(bytes, 1u << 30));
            if (got < 0 && errno == EINTR) continue;
            if (got <= 0) throw std::runtime_error("Incomplete input read");
            p += got;
            bytes -= static_cast<std::size_t>(got);
        }
    }
};

inline unsigned index(const std::string& text, unsigned extent) {
    unsigned v = 0;
    const char* end = text.data() + text.size();
    const auto result = std::from_chars(text.data(), end, v);
    if (result.ec != std::errc{} || result.ptr != end || v > (extent - 1) / 64)
        throw std::runtime_error("Invalid or out-of-volume block index");
    return v;
}
} // namespace intake

template<class T>
std::unique_ptr<T[]> load(const std::filesystem::path& path, std::size_t n) {
    static_assert(std::is_trivially_copyable_v<T> && std::is_trivially_default_constructible_v<T>);
    if (n > std::size_t(std::numeric_limits<std::ptrdiff_t>::max()) / sizeof(T))
        throw std::runtime_error("Input size overflow");
    intake::Input in;
    in.open(AT_FDCWD, path);
    if (in.length() != n * sizeof(T)) throw std::runtime_error("Wrong binary input size");
    auto out = std::make_unique_for_overwrite<T[]>(n);
    in.read_all(out.get(), n * sizeof(T));
    return out;
}

// Pointers in dir borrow this store's stable allocation or the zero marker.
struct Store {
    direct::Directory dir;
    std::size_t declared, stored;
    std::unique_ptr<direct::Byte[]> payload;
};

inline Store read_blocks(const std::filesystem::path& manifest, direct::Shape shape) {
    for (unsigned n : {shape.x, shape.y, shape.z})
        if (!n || n > 262144) throw std::runtime_error("Invalid volume extent");

    intake::Input root, list;
    root.open(AT_FDCWD, manifest.has_parent_path() ? manifest.parent_path() : ".", true);
    list.open(root.get(), manifest.filename());
    const auto bytes = list.length();
    if (bytes > 8u * 1024 * 1024) throw std::runtime_error("Manifest exceeds 8 MiB");
    std::string body(bytes, '\0');
    list.read_all(body.data(), bytes);
    if (body.find('\0') != std::string::npos) throw std::runtime_error("NUL in manifest");

    std::map<direct::Key, std::string> names;
    std::size_t stored = 0;
    std::istringstream lines(std::move(body));
    for (std::string line; std::getline(lines, line);) {
        std::istringstream fields(std::move(line));
        std::string z, y, x, name, extra;
        if (!(fields >> z)) continue;
        if (!(fields >> y >> x >> name) || (fields >> extra))
            throw std::runtime_error("Expected bz by bx relative_filename or bz by bx -");
        const auto key = direct::block_key(intake::index(x, shape.x), intake::index(y, shape.y),
                                           intake::index(z, shape.z));
        std::replace(name.begin(), name.end(), '\\', '/');
        if (name.empty() || name.size() > 4095 || name.front() == '/' || name.find(':') != std::string::npos)
            throw std::runtime_error("Expected a relative block path of at most 4095 bytes");
        if (names.size() == 6144) throw std::runtime_error("More than 6144 block declarations");
        if (name != "-") ++stored;
        if (!names.emplace(key, std::move(name)).second)
            throw std::runtime_error("Duplicate block key");
    }
    if (!lines.eof() || lines.bad()) throw std::runtime_error("Manifest parse failure");

    Store out{direct::Directory(names.size()), names.size(), stored,
              std::make_unique_for_overwrite<direct::Byte[]>(stored * direct::cube_bytes)};
    auto dst = out.payload.get();
    for (const auto& [key, name] : names) {
        if (name == "-") {
            out.dir.add(key, &direct::empty_marker);
            continue;
        }
        try {
            intake::Input cube;
            cube.open(root.get(), name);
            if (cube.length() != direct::cube_bytes) throw std::runtime_error("Expected full 64-cube");
            cube.read_all(dst, direct::cube_bytes);
        } catch (const std::runtime_error& error) {
            throw std::runtime_error("Block bz by bx " + std::to_string(key >> 24) + " " +
                std::to_string((key >> 12) & 4095) + " " + std::to_string(key & 4095) +
                ": " + error.what());
        }
        out.dir.add(key, dst);
        dst += direct::cube_bytes;
    }
    return out;
}
} // namespace nativeview
