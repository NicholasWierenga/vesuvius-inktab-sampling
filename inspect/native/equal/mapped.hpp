// SPDX-License-Identifier: MIT
#pragma once

#include <cstddef>
#include <cstdint>
#include <span>
#include <stdexcept>
#include <utility>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace itd {

// Linux. The caller must keep the completed file stable throughout verification.
// fstat checks the open object only. Concurrent truncation can cause SIGBUS.
class Mapped final {
    int fd_ = -1;
    struct stat before_ {};
    void* address_ = MAP_FAILED;
    std::size_t size_ = 0;

    // Delegation makes destruction run even if acquisition throws partway.
    Mapped() noexcept = default;

    bool release() noexcept {
        bool ok = true;
        if (address_ != MAP_FAILED) {
            ok = ::munmap(address_, size_) == 0;
            address_ = MAP_FAILED;
            size_ = 0;
        }
        if (fd_ >= 0) {
            if (::close(fd_) != 0) ok = false;
            fd_ = -1;
        }
        return ok;
    }

public:
    explicit Mapped(const char* path, std::size_t min_bytes, std::size_t max_bytes)
        : Mapped() {
        if (!path || !*path || min_bytes > max_bytes)
            throw std::invalid_argument("invalid input path or size bounds");
        fd_ = ::open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY | O_NOFOLLOW);
        if (fd_ < 0) throw std::runtime_error("cannot open input");
        if (::fstat(fd_, &before_) != 0 || !S_ISREG(before_.st_mode))
            throw std::runtime_error("expected a regular input file");
        const auto n = before_.st_size;
        if (n <= 0 || std::cmp_less(n, min_bytes) || std::cmp_greater(n, max_bytes))
            throw std::runtime_error("input length outside bounds");
        size_ = static_cast<std::size_t>(n);
        address_ = ::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd_, 0);
        if (address_ == MAP_FAILED || address_ == nullptr)
            throw std::runtime_error("cannot map input");
    }

    Mapped(const Mapped&) = delete;
    Mapped& operator=(const Mapped&) = delete;
    ~Mapped() noexcept { release(); }

    // Any spans obtained here expire at finish() or destruction.
    std::span<const std::uint8_t> bytes() const noexcept {
        if (address_ == MAP_FAILED) return {};
        return {static_cast<const std::uint8_t*>(address_), size_};
    }

    void finish() {
        struct stat after {};
        const bool stable = fd_ >= 0 && ::fstat(fd_, &after) == 0 &&
            before_.st_dev == after.st_dev && before_.st_ino == after.st_ino &&
            before_.st_size == after.st_size && before_.st_mode == after.st_mode &&
            before_.st_mtim.tv_sec == after.st_mtim.tv_sec &&
            before_.st_mtim.tv_nsec == after.st_mtim.tv_nsec &&
            before_.st_ctim.tv_sec == after.st_ctim.tv_sec &&
            before_.st_ctim.tv_nsec == after.st_ctim.tv_nsec;
        if (!release()) throw std::runtime_error("input cleanup failed");
        if (!stable) throw std::runtime_error("cannot confirm stable input");
    }
};

} // namespace itd