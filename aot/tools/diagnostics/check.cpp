#include "coop_flight.h"

#include <algorithm>
#include <cassert>
#include <iostream>
#include <sstream>

using namespace flight;

static Sample sample(uint32_t frame, uint32_t bad = 0) {
    Sample s{};
    s.relative_us = uint64_t(frame) * 100;
    s.frame = frame;
    s.bad_frames = bad;
    return s;
}

static void wrap_and_trigger() {
    Ring ring;
    constexpr uint32_t trigger = 10000;
    for (uint32_t frame = 0; frame <= trigger + Ring::post; ++frame) {
        assert(!ring.frozen());
        assert(ring.record(sample(frame, frame >= trigger), frame > trigger));
    }
    assert(ring.frozen() && ring.size() == Ring::capacity);
    assert(!ring.record(sample(123)));
    uint32_t next = trigger + Ring::post + 1 - Ring::capacity;
    assert(ring.visit([&](const Sample& s, bool marked) {
        assert(s.frame == next++ && s.relative_us == uint64_t(s.frame) * 100);
        assert(marked == (s.frame == trigger));
    }));
    assert(next == trigger + Ring::post + 1);
}

static void early_and_gap() {
    Ring ring;
    std::ostringstream out;
    assert(!write_csv(out, ring) && out.str().empty());
    assert(ring.record(sample(50), true));
    assert(ring.record(sample(52, 1)));
    assert(ring.record(sample(53)));
    ring.freeze();
    assert(ring.size() == 3 && write_csv(out, ring));
    const auto text = out.str();
    assert(std::count(text.begin(), text.end(), '\n') == 4);
    assert(text.find("\n50,1,0,5000,") != std::string::npos);
    assert(text.find("\n52,0,1,5200,") != std::string::npos);
    assert(text.find("\n53,0,0,5300,") != std::string::npos);
    out.setstate(std::ios::badbit);
    assert(!write_csv(out, ring));
}

static void first_and_counter_rollover() {
    Ring ring;
    for (uint32_t i = 0; i <= Ring::post; ++i)
        assert(ring.record(sample(UINT32_MAX - 2 + i, i == 0)));
    assert(ring.frozen() && ring.size() == Ring::post + 1);
    std::ostringstream out;
    assert(write_csv(out, ring) && out.str().find("\n0,0,0,0,") != std::string::npos);
}

int main() {
#ifdef NDEBUG
#error Run the fixture with assertions enabled
#endif
    static_assert(sizeof(Ring) <= 4096 * 64 + 64);
    wrap_and_trigger();
    early_and_gap();
    first_and_counter_rollover();
    std::cout << "synthetic checks passed, sample bytes " << sizeof(Sample)
              << ", ring bytes " << sizeof(Ring) << ", post " << Ring::post << '\n';
}
