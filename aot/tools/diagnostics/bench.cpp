#include "coop_flight.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <iostream>

using namespace flight;

// Volatile indirect dispatch prevents the compiler collapsing old overwritten writes.
// Its call cost and synthetic field updates are part of the measured interval.
static bool (*volatile append)(Ring&, const Sample&) =
    [](Ring& ring, const Sample& s) { return ring.record(s); };

int main() {
    using Clock = std::chrono::steady_clock;
    constexpr uint32_t count = 5000000;
    std::array<double, 5> times{};
    for (auto& ns : times) {
        Ring ring;
        Sample sample{};
        const auto start = Clock::now();
        for (uint32_t i = 0; i < count; ++i) {
            sample.frame = i;
            sample.shared_rng = i ^ 0x55555555u;
            if (!append(ring, sample)) return 1;
        }
        ns = std::chrono::duration<double, std::nano>(Clock::now() - start).count() / count;
        ring.freeze();
        uint32_t expected = count - Ring::capacity;
        bool valid = true;
        ring.visit([&](const Sample& s, bool trigger) {
            valid &= !trigger && s.frame == expected && s.shared_rng == (expected ^ 0x55555555u);
            ++expected;
        });
        if (!valid || expected != count) return 2;
    }
    std::cout << "synthetic writer, " << count << " records/trial, ns/record";
    for (auto ns : times) std::cout << ' ' << ns;
    std::sort(times.begin(), times.end());
    std::cout << ", median " << times[2] << '\n';
}
