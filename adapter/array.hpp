// Test-only single-worker, in-memory boundary for vc_reader's CPU grid sampler.
// No Zarr transport, codecs or disk layer. Fail on an unexpected blocking read.
#pragma once
#include "reader_types.hpp"
#include "memory_cache.hpp"
#include <atomic>
#include <utility>
namespace vcr {
struct ArraySpec {
    Index shape{4066,2264,2264}, chunks{128,128,128};
    std::vector<std::uint8_t> fill{0};
    std::size_t itemsize = 1;
};
class Array {
    ArraySpec spec_;
    Index grid_{32,18,18};
public:
    MemoryCache cache{4*1024*1024, 1, false};
    const ArraySpec& spec() const { return spec_; }
    int ndim() const { return 3; }
    const Index& chunk_grid() const { return grid_; }
    std::pair<bool,ChunkPtr> cached_chunk(const Index& index) {
        return cache.get(chunkKey(index,"/"));
    }
    ChunkPtr chunk(const Index&) { throw std::logic_error("attempted blocking read"); }
    template <class... Args> void read_many(Args&&...) { throw std::logic_error("unexpected progressive load"); }
    template <class F> void parallel_for(std::size_t n, F work) {
        for (std::size_t i=0; i<n; ++i) work(i);
    }
};
}
