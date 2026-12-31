#pragma once

#include <array>
#include <cstdint>
#include <ostream>
#include <type_traits>

namespace flight {
using std::uint16_t;
using std::uint32_t;
using std::uint64_t;

struct Sample {
    uint64_t relative_us;
    uint32_t frame;
    uint32_t shared_rng, thread_rng, secondary_rng, rng_calls, input_count;
    uint32_t bad_frames, sim_us, draw_us, sync_tick_us, flags;
    uint16_t plus44, plus46, waits_local, waits_peer, lead_frames, rtt_ms;
};
static_assert(sizeof(Sample) == 64 && std::is_trivially_copyable_v<Sample>);

// One writer. Read on the same thread after freezing, or after an external handoff.
class Ring {
public:
    static constexpr uint64_t capacity = 4096;
    static constexpr uint64_t post = 120;
    static_assert(post < capacity);

    bool record(const Sample& s, bool request = false) noexcept {
        if (stopped_) return false;
        slots_[written_ % capacity] = s;
        ++written_;
        if (!trigger_ && (request || s.bad_frames)) trigger_ = written_;
        if (trigger_ && written_ - trigger_ == post) freeze();
        return true;
    }

    void freeze() noexcept { stopped_ = true; }
    bool frozen() const noexcept { return stopped_; }
    uint64_t size() const noexcept { return written_ < capacity ? written_ : capacity; }

    template <class Visitor>
    bool visit(Visitor&& consume) const {
        if (!frozen()) return false;
        const auto start = written_ - size();
        for (auto i = start; i < written_; ++i)
            consume(slots_[i % capacity], i + 1 == trigger_);
        return true;
    }

private:
    std::array<Sample, capacity> slots_{};
    uint64_t written_ = 0;
    uint64_t trigger_ = 0;  // 1-based ordinal, zero until first trigger
    bool stopped_ = false;
};

inline bool write_csv(std::ostream& out, const Ring& ring) {
    if (!ring.frozen()) return false;
    out << "frame,trigger,discontinuity,relative_us,plus44,plus46,bad_frames,"
           "shared_rng,thread_rng,secondary_rng,rng_calls,input_count,sim_us,draw_us,"
           "sync_tick_us,flags,waits_local,waits_peer,lead_frames,rtt_ms\n";
    bool first = true;
    uint32_t previous = 0;
    ring.visit([&](const Sample& s, bool trigger) {
        const bool gap = !first && s.frame != static_cast<uint32_t>(previous + 1u);
        previous = s.frame;
        first = false;
        out << s.frame << ',' << int(trigger) << ',' << int(gap) << ',' << s.relative_us
            << ',' << s.plus44 << ',' << s.plus46 << ',' << s.bad_frames
            << ',' << s.shared_rng << ',' << s.thread_rng << ',' << s.secondary_rng
            << ',' << s.rng_calls << ',' << s.input_count << ',' << s.sim_us
            << ',' << s.draw_us << ',' << s.sync_tick_us << ',' << s.flags
            << ',' << s.waits_local << ',' << s.waits_peer << ',' << s.lead_frames
            << ',' << s.rtt_ms << '\n';
    });
    return out.good();
}
}  // namespace flight
