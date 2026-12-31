#include "coop_diagnostics.h"
#include "coop_profile.h"
#include "coop_recorder.h"


#include <cstdlib>
#include <rex/cvar.h>

REXCVAR_DEFINE_STRING(ao2_profile, "", "Online",
                      "Require the paired settings and bounded capture for play or trace. Empty disables it.");
REXCVAR_DECLARE(double, ao2_coop_lod_scale);

namespace ao2::diagnostics
{
  namespace
  {
    // Capture lifetime extends through any late callbacks from detached status
    // watchers. Stop joins its worker and closes both streams before shutdown.
    std::atomic<Recorder*> active{nullptr};
    std::unique_ptr<Recorder> owner;
    std::string startup_profile;
    std::atomic<bool> dirty{false};
    // Simulation thread only. Observations since the previous new record.
    uint32_t previous_tick_us = UINT32_MAX;
    uint32_t previous_engine_us = UINT32_MAX;
    uint32_t extra_draw_us = 0;
    uint32_t Micros(double ms)
    {
      return ms >= 0.0 ? uint32_t(std::min(ms * 1000., double(UINT32_MAX - 1))) : UINT32_MAX;
    }

    Resolution Effective()
    {
      return Resolve(REXCVAR_GET(ao2_profile), [](const Key& k) -> std::optional<std::string> {
        using Type = rex::cvar::FlagType;
        const auto* entry = rex::cvar::GetFlagInfo(k.name);
        if (!entry || !entry->getter) return {};
        if ((k.type == Kind::Boolean && entry->type == Type::Boolean) ||
            (k.type == Kind::Integer && entry->type == Type::Int32)) return entry->getter();
        if (k.type == Kind::Language && entry->type == Type::String)
          return "\"" + entry->getter() + "\"";
        if (k.type == Kind::Real && entry->type == Type::Double)
        {
          // SDK GetFlagByName rounds to six decimals. Check the stored
          // scale directly so distinct doubles cannot round to a match.
          return REXCVAR_GET(ao2_coop_lod_scale) == 2.0 ? "2.0" : "different";
        }
        return {};
      });
    }

    std::string Label(const char* key)
    {
      std::string tag;
      if (auto* env = std::getenv(key)) tag = env;
      if (tag.size() > 64 || tag.find_first_not_of(
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-") != std::string::npos)
        throw std::runtime_error(std::string("Invalid trial tag for ") + key);
      return tag;
    }
  }

  std::string SharedSettings()
  {
    if (!Managed() || dirty.load()) return {};
    auto current = Effective();
    if (current.bytes != startup_profile)
    {
      if (!dirty.exchange(true))
        std::fputs("Paired settings changed. Stop and restart both peers before another session.\n", stderr);
      if (auto* p = active.load()) p->Request(Recorder::Changed);
      return {};
    }
    return current.bytes;
  }

  void Start()
  {
    const auto& mode = REXCVAR_GET(ao2_profile);
    if (mode.empty()) return;
    auto profile = Effective();
    if (profile.bytes.empty()) throw std::runtime_error("Invalid paired settings\n" + profile.errors);
    const auto tag = Label("AO2_RUN_ID");
    const auto level = Label("AO2_LEVEL");
    const auto dir = NewRun("diagnostics");
    if (!Publish(dir / "capture-v1.toml", "mode = \"" + mode + "\"\nrun = \"" + tag +
                 "\"\nlevel = \"" + level + "\"\n") || !Publish(dir / "effective.toml", profile.bytes))
      throw std::runtime_error("Cannot export paired settings");
    startup_profile = std::move(profile.bytes);
    owner = std::make_unique<Recorder>(dir, mode == "trace");
    active.store(owner.get());
    // SDK callbacks run only on a setter, never in the per-frame sampler.
    // Once drift is observed require a fresh process, even after reversion.
    auto validate = [](std::string_view, std::string_view) { (void)SharedSettings(); };
    for (const Key& k : keys) rex::cvar::RegisterChangeCallback(k.name, validate);
    rex::cvar::RegisterChangeCallback("ao2_profile", validate);
  }

  void Stop()
  {
    if (auto* p = active.exchange(nullptr)) p->Stop();
  }
  bool Managed() { return active.load() != nullptr; }
  bool Recording() { auto* p = active.load(); return p && p->Recording(); }
  bool Tracing() { auto* p = active.load(); return p && p->Tracing(); }
  void Trace(std::string_view frame) { if (auto* p = active.load()) p->Write(frame, false); }
  void Event(std::string_view line)
  {
    if (auto* p = active.load()) p->Write(std::string(line) + "\n", true);
  }
  void Disconnect() { if (auto* p = active.load()) p->Disconnect(); }
  void SyncTick(double tick_ms, uint32_t bad)
  {
    previous_tick_us = Micros(tick_ms);
    if (bad) if (auto* p = active.load()) p->Request(Recorder::Mismatch);
  }

  void EngineTime(double ms, bool extra_draw)
  {
    if (!Recording()) return;
    if (extra_draw) extra_draw_us += std::min(Micros(ms), UINT32_MAX - extra_draw_us);
    else previous_engine_us = Micros(ms);
  }

  void Sample(uint32_t frame, uint16_t plus44, uint16_t plus46, uint32_t bad,
              uint32_t rng, uint32_t thread_rng, uint32_t secondary, uint32_t inputs,
              uint32_t calls, int32_t lead, int32_t waits, int32_t peer_waits, int32_t rtt, uint32_t session)
  {
    auto* p = active.load();
    if (!p) return;
    auto count = [](int32_t v) { return v < 0 ? uint16_t(UINT16_MAX) : uint16_t(std::min(v, 65534)); };
    flight::Sample s{};
    s.frame = frame;
    s.plus44 = plus44;
    s.plus46 = plus46;
    s.shared_rng = rng;
    s.thread_rng = thread_rng;
    s.secondary_rng = secondary;
    s.input_count = inputs;
    s.rng_calls = calls;
    s.bad_frames = bad;
    s.sync_tick_us = previous_tick_us;
    s.sim_us = previous_engine_us;
    s.draw_us = extra_draw_us;
    previous_tick_us = previous_engine_us = UINT32_MAX;
    extra_draw_us = 0;
    s.waits_local = count(waits);
    s.waits_peer = count(peer_waits);
    s.lead_frames = count(lead);
    s.rtt_ms = count(rtt);
    p->Record(s, session);
  }

  void ManualCapture()
  {
    if (auto* p = active.load()) p->Request(Recorder::Manual);
  }
}
REXCVAR_DEFINE_COMMAND(ao2_capture, []() { ao2::diagnostics::ManualCapture(); }, "Debug",
                       "Mark the next managed online record and capture 120 further new frames");
