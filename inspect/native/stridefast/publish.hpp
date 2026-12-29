#pragma once

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <system_error>

#include <fcntl.h>
#include <linux/fs.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

namespace nativeview {

// Linux, trusted private local directory and stable, already encoded ITD1 bytes.
// No concurrent directory mutators. The commit is atomic, not crash-durable.
inline void publish(const std::filesystem::path& dest, const std::uint8_t* data,
                    std::size_t bytes) {
    if (!data || bytes < 50 || bytes > 32 + 18 * 4194304 || (bytes - 32) % 18)
        throw std::invalid_argument("invalid ITD1 byte span");
    const auto name = dest.filename().string();
    if (name.empty() || name == "." || name == ".." ||
        dest.native().find('\0') != std::string::npos)
        throw std::invalid_argument("invalid output name");

    auto fail = [](const char* step) {
        const int code = errno;
        throw std::system_error(code, std::generic_category(), step);
    };
    const auto parent = dest.has_parent_path() ? dest.parent_path() : std::filesystem::path(".");
    const int dir = ::open(parent.c_str(), O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY);
    if (dir < 0) fail("open output directory");

    int fd = -1;
    std::string tmp;
    bool created = false, identified = false;
    struct stat original {};
    auto close_file = [&] {
        const int old = fd;
        fd = -1; // On Linux do not retry a failed close.
        if (::close(old) != 0) fail("close ITD1");
    };
    auto same = [&](const struct stat& s) {
        return s.st_dev == original.st_dev && s.st_ino == original.st_ino;
    };
    try {
        const auto prefix = (name.front() == '.' ? "_itd-" : ".itd-") +
                            std::to_string(::getpid()) + "-";
        for (int i = 0; i < 64; ++i) {
            tmp = prefix + std::to_string(i) + ".part";
            fd = ::openat(dir, tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL |
                         O_NOFOLLOW | O_CLOEXEC, 0600);
            if (fd >= 0) { created = true; break; }
            if (errno != EEXIST) fail("create ITD1 temporary");
        }
        if (!created) throw std::runtime_error("no free ITD1 temporary name");
        if (::fstat(fd, &original) != 0) fail("identify ITD1 temporary");
        identified = true;
        for (std::size_t pos = 0; pos < bytes; ) {
            const auto n = ::write(fd, data + pos, bytes - pos);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) fail("write ITD1");
            if (!n) throw std::runtime_error("ITD1 write made no progress");
            pos += static_cast<std::size_t>(n);
        }
        close_file();

        fd = ::openat(dir, tmp.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
        if (fd < 0) fail("reopen ITD1");
        struct stat check {};
        if (::fstat(fd, &check) != 0) fail("inspect reopened ITD1");
        if (!same(check) || !S_ISREG(check.st_mode) || check.st_nlink != 1 ||
            check.st_size != static_cast<off_t>(bytes))
            throw std::runtime_error("ITD1 temporary changed");
        std::array<std::uint8_t, 128 * 1024> buf;
        for (std::size_t pos = 0; ; ) {
            // One final one-byte read must return EOF.
            const auto n = ::read(fd, buf.data(), std::min(buf.size(), bytes - pos + 1));
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) fail("read back ITD1");
            if (!n && pos == bytes) break;
            const auto count = static_cast<std::size_t>(n);
            if (!count || count > bytes - pos || std::memcmp(data + pos, buf.data(), count))
                throw std::runtime_error("ITD1 readback mismatch");
            pos += count;
        }
        close_file();
        if (::fstatat(dir, tmp.c_str(), &check, AT_SYMLINK_NOFOLLOW) != 0)
            fail("inspect verified ITD1 name");
        if (!same(check)) throw std::runtime_error("ITD1 name changed");
        if (::syscall(SYS_renameat2, dir, tmp.c_str(), dir, name.c_str(), RENAME_NOREPLACE) != 0)
            fail("commit ITD1 without overwrite");
    } catch (...) {
        if (fd >= 0) ::close(fd);
        struct stat s {};
        if (created && (!identified ||
            (::fstatat(dir, tmp.c_str(), &s, AT_SYMLINK_NOFOLLOW) == 0 && same(s))))
            ::unlinkat(dir, tmp.c_str(), 0); // Best effort. Never remove the destination.
        ::close(dir);
        throw;
    }
    ::close(dir);
}

} // namespace nativeview
