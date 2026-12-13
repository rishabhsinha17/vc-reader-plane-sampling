// CPU plane replay never creates a surface-resampling pool.
#pragma once
#include <stdexcept>
#include <thread>
namespace vcr {
struct ThreadPool {
    template<class F> void parallel_for(std::size_t, F) {
        throw std::logic_error("unexpected surface pool");
    }
};
struct StaticPool {
    explicit StaticPool(unsigned) {}
    ThreadPool impl;
    ThreadPool* pool = &impl;
};
}
