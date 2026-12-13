// Compare exact point outputs, boundary flags and lookup counts across two builds.
// The numerical edge cases in this file are excluded from all timing results.
#include "sample_point.hpp"
#include <bit>
#include <cstring>
#include <fstream>
#include <iostream>
#include <limits>
#include <random>
#include <stdexcept>
#include <unistd.h>
#include <vector>

struct Lookup {
    std::int64_t shape[3]{11, 13, 19}, block[3]{4, 5, 8}, stride[3]{13*19*4, 19*4, 4};
    float fill = -3.25f;
    std::vector<float> values;
    int policy = 0;
    unsigned calls = 0;

    float load(const unsigned char* p) const {
        float x;
        std::memcpy(&x, p, 4);
        return x;
    }

    const unsigned char* voxel(const std::int64_t* v, bool& available) {
        ++calls;
        for (int i = 0; i < 3; ++i)
            if (v[i] < 0 || v[i] >= shape[i]) throw std::logic_error("out of range");
        const auto chunk = v[0]/block[0] + v[1]/block[1] + v[2]/block[2];
        if (policy && chunk % 3 == 1) {
            available = policy == 1;  // Known fill, or a cache miss.
            return nullptr;
        }
        return reinterpret_cast<const unsigned char*>(values.data() + (v[0]*13 + v[1])*19 + v[2]);
    }
};

int main() {
    if (isatty(STDOUT_FILENO)) return 2;
    Lookup lookup;
    std::ifstream in("crop/0_8_11_10", std::ios::binary);
    std::vector<unsigned char> crop(128*128*128);
    in.read(reinterpret_cast<char*>(crop.data()), crop.size());
    if (!in.good()) return 2;
    std::mt19937 rng(71385);
    const std::int64_t base[] = {3, 4, 8};
    const float edge[] = {0.f, -0.f, 1.f, std::numeric_limits<float>::denorm_min(),
                          -23.f, INFINITY, -INFINITY, NAN};
    for (int mode = 0; mode < 3; ++mode) {
        lookup.values.resize(11*13*19);
        for (auto& v : lookup.values) {
            v = float(crop[rng() % crop.size()]);
            if (mode == 1) v = (v - 60.25f) * 0.01237f;
            if (mode == 2) v = edge[rng() % 8];
        }
        for (lookup.policy = 0; lookup.policy < 3; ++lookup.policy) {
            for (int mask = 0; mask < 8; ++mask) {
                for (int j = 0; j < 4096; ++j) {
                    float c[3];
                    for (int i = 0; i < 3; ++i) {
                        c[i] = float(int(rng() % (lookup.shape[i] + 2)) - 1 - int(base[i]));
                        if ((mask >> i) & 1) c[i] += float(1 + rng() % 65534) / 65536.f;
                    }
                    if (j < 8) c[j % 3] = edge[j];
                    for (int order : {0, 1}) {
                        lookup.calls = 0;
                        float value = 42;
                        const bool ok = vcr::sampling::point(lookup, base, c, order, value);
                        const bool inside = vcr::sampling::pointInside(lookup.shape, base, c, order);
                        const std::uint32_t out[] = {
                            std::bit_cast<std::uint32_t>(value),
                            (lookup.calls << 2) | (unsigned(inside) << 1) | unsigned(ok)
                        };
                        std::cout.write(reinterpret_cast<const char*>(out), sizeof(out));
                    }
                }
            }
        }
    }
}
