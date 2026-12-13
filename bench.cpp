// The serial adapter supplies the two resident chunks. Everything from
// grid::sampleCached through the display conversion is the upstream CPU path.
#include "array.hpp"
#include "vc_reader/display.hpp"
#include "vc_reader/grid.hpp"

#include <algorithm>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <sys/resource.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/evp.h>
#endif

namespace g = vcr::grid;
using Clock = std::chrono::steady_clock;
using Bytes = std::vector<std::uint8_t>;
constexpr int frames = 12;

void require(bool ok, const char* why) {
    if (!ok) throw std::runtime_error(why);
}

void addChunk(vcr::Array& a, int x) {
    std::ifstream in("crop/0_8_11_" + std::to_string(x), std::ios::binary);
    auto chunk = std::make_shared<vcr::Chunk>(128 * 128 * 128);
    in.read(reinterpret_cast<char*>(chunk->data()), chunk->size());
    require(in.good() && in.peek() == EOF, "wrong crop length");
    a.cache.put("8/11/" + std::to_string(x), std::move(chunk));
}

class Digest {
    bool emit;
#ifdef __APPLE__
    CC_SHA256_CTX ctx;
#else
    std::unique_ptr<EVP_MD_CTX, decltype(&EVP_MD_CTX_free)> ctx{EVP_MD_CTX_new(), EVP_MD_CTX_free};
#endif
public:
    explicit Digest(bool raw) : emit(raw) {
#ifdef __APPLE__
        CC_SHA256_Init(&ctx);
#else
        require(ctx && EVP_DigestInit_ex(ctx.get(), EVP_sha256(), nullptr) == 1, "SHA-256 init");
#endif
    }

    template<class T> void add(const std::vector<T>& data) {
        const auto bytes = data.size() * sizeof(T);
        if (!bytes) return;
#ifdef __APPLE__
        CC_SHA256_Update(&ctx, data.data(), static_cast<CC_LONG>(bytes));
#else
        require(EVP_DigestUpdate(ctx.get(), data.data(), bytes) == 1, "SHA-256 update");
#endif
        if (emit) std::cout.write(reinterpret_cast<const char*>(data.data()), bytes);
    }

    std::string hex() {
        unsigned char bytes[32];
#ifdef __APPLE__
        CC_SHA256_Final(bytes, &ctx);
#else
        require(EVP_DigestFinal_ex(ctx.get(), bytes, nullptr) == 1, "SHA-256 final");
#endif
        std::ostringstream out;
        for (unsigned char b : bytes)
            out << std::hex << std::setfill('0') << std::setw(2) << unsigned(b);
        return out.str();
    }
};

// Generated view positions, in level-zero XYZ. The XY pan crosses x=1408.
g::Plane plane(const std::string& name, int t) {
    const float step = 1.0f / 1.5f;
    const float x = 1294.31f + t * 1.25f, y = 1416.38f + t * 0.375f, z = 1040.f + t;
    if (name == "aligned")
        return {{1296.f+t,1416,z}, {1,0,0}, {0,1,0}, {0,0,1}, 208,104};
    if (name == "mixed2x")
        return {{1296.f+t,1416,z}, {.5f,0,0}, {0,.5f,0}, {0,0,1}, 320,160};
    if (name == "yz")
        return {{1399.f+t,y,1030.21f}, {0,step,0}, {0,0,step}, {1,0,0}, 160,160};
    if (name == "xz")
        return {{x,1440.f+t,1030.21f}, {step,0,0}, {0,0,step}, {0,1,0}, 320,160};
    return {{x, name == "miss" ? 1500.38f : y, name == "xyz" ? z+.375f : z},
            {step,0,0}, {0,step,0}, {0,0,1}, 320,160};
}

void run(vcr::Array& array, const std::string& name, bool emit, bool warm) {
    Digest digest(emit);
    const auto hits = array.cache.hits(), misses = array.cache.misses();
    std::chrono::nanoseconds elapsed{}, sampling{};
    std::uint64_t missingPixels = 0, requestedChunks = 0, pixels = 0;
    for (int t = 0; t < frames; ++t) {
        g::Frame frame;
        frame.plane = plane(name, t);
        const auto n = std::size_t(frame.width()) * frame.height();
        g::Request request;
        request.levels = {{&array, {'u', 1, false}}};
        request.order = name == "nearest" ? 0 : 1;
        request.reportInside = name == "measure";
        Bytes values(n), coverage(n);
        g::Pending pending;

        const auto start = Clock::now();
        auto result = g::sampleCached(frame, request, &pending);
        const auto sampled = Clock::now();
        vcr::display::toUint8(result.values.data(), n, values.data(), coverage.data());
        const auto end = Clock::now();
        elapsed += std::chrono::duration_cast<std::chrono::nanoseconds>(end - start);
        sampling += std::chrono::duration_cast<std::chrono::nanoseconds>(sampled - start);

        require(result.values.size() == n && result.level.size() == n && result.missingChunks.size() == 1, "shape");
        require(result.cudaFailure.empty() && pending.coarse.empty(), "unexpected fallback");
        require(result.inside.size() == (request.reportInside ? n : 0), "inside shape");
        require(pending.empty() == (name != "miss"), "pending");
        const auto missing = std::count(result.level.begin(), result.level.end(), g::Result::kMissing);
        require((missing > 0) == (name == "miss"), "unexpected miss");
        require(std::size_t(std::count(coverage.begin(), coverage.end(), 1)) + missing == n, "coverage");
        require(std::all_of(result.inside.begin(), result.inside.end(), [](auto v) {return v == 1;}), "inside");
        pixels += n;
        missingPixels += missing;
        digest.add(result.values);
        digest.add(result.level);
        digest.add(result.inside);
        digest.add(values);
        digest.add(coverage);
        digest.add(result.missingChunks[0]);
        for (const auto& read : pending.target) {
            require(read.chunks == result.missingChunks[0] && !read.chunks.empty(), "pending chunk keys");
            digest.add(read.chunks);
            digest.add(read.pixels);
            requestedChunks += read.chunks.size();
        }
    }
    if (!warm)
        std::cerr << name << ' ' << elapsed.count() << ' ' << sampling.count() << ' ' << pixels << ' '
                  << array.cache.hits()-hits << ' ' << array.cache.misses()-misses << ' ' << missingPixels
                  << ' ' << requestedChunks << ' ' << digest.hex() << '\n';
}

int main(int argc, char** argv) {
    vcr::Array array;
    addChunk(array, 10);
    addChunk(array, 11);
    const bool emit = argc > 1 && std::string(argv[1]) == "--emit";
    require(!emit || !isatty(STDOUT_FILENO), "binary output requires a pipe");
    const std::vector<std::string> cases = {
        "xy", "measure", "xz", "yz", "mixed2x", "aligned", "xyz", "nearest", "miss"
    };
    for (const auto& name : cases) run(array, name, false, true);
    for (const auto& name : cases) run(array, name, emit, false);
    require(array.cache.nbytes() == 4194304 && array.cache.size() == 2, "cache bound");
    rusage usage{};
    require(!getrusage(RUSAGE_SELF, &usage), "RSS unavailable");
    std::uint64_t bytes = usage.ru_maxrss;
#ifndef __APPLE__
    bytes *= 1024;  // Linux reports KiB.
#endif
    std::cerr << "memory " << array.cache.nbytes() << ' ' << bytes << '\n';
}
