#pragma once
#include "coop_capture.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <vector>

namespace ao2::diagnostics
{
  using Clock = std::chrono::steady_clock;

  // Per-instance output root in the working directory. Retire only recorder-owned
  // files. Never recursively delete a folder or follow a directory symlink.
  inline fs::path NewRun(const fs::path& root)
  {
    fs::create_directories(root);
    if (fs::is_symlink(root)) throw std::runtime_error("diagnostics root is a symlink");
    std::vector<fs::path> runs;
    for (const auto& entry : fs::directory_iterator(root))
    {
      const auto name = entry.path().filename().string();
      if (name.starts_with("run-") && name.size() == 23 &&
          name.find_first_not_of("0123456789", 4) == std::string::npos &&
          !entry.is_symlink() && entry.is_directory() &&
          fs::is_regular_file(fs::symlink_status(entry.path() / "capture-v1.toml")))
        runs.push_back(entry.path());
    }
    std::sort(runs.begin(), runs.end());
    for (size_t i = 0; i + 2 < runs.size(); ++i)
    {
      for (auto file : {"sync_trace.log.1", "sync_trace.log", "events.log.1", "events.log",
                        "flight.csv", "flight.csv.partial", "effective.toml", "effective.toml.partial",
                        "status.toml", "status.toml.partial", "capture-v1.toml"})
        fs::remove(runs[i] / file);
      std::error_code ec;
      fs::remove(runs[i], ec); // succeeds only on an empty directory
    }
    auto now = std::chrono::system_clock::now().time_since_epoch();
    auto id = std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
    auto path = root / ("run-" + std::to_string(id));
    if (!fs::create_directory(path)) throw std::runtime_error("diagnostic run path occupied");
    return path;
  }

  // One simulation producer. The producer owns the ring only in Writing.
  // The watchdog may claim an idle ring, never a busy one, before cold export.
  class Recorder
  {
  public:
    enum Reason : uint32_t { Mismatch = 1, Stutter = 2, Manual = 4, Changed = 8 };
    explicit Recorder(fs::path dir, bool trace,
                      std::chrono::milliseconds stall = std::chrono::seconds(10))
      : dir_(std::move(dir)), tracing_(trace), stall_(stall)
    {
      if (trace)
      {
        trace_.Open(dir_ / "sync_trace.log", 120 * MiB);
        events_.Open(dir_ / "events.log", 4 * MiB);
      }
      worker_ = std::jthread([this](std::stop_token token) { Watch(token); });
    }
    ~Recorder() { Stop(); }
    void Stop()
    {
      if (!worker_.joinable()) return;
      worker_.request_stop();
      worker_.join();
      std::lock_guard lock(files_);
      tracing_ = false;
      trace_.Close();
      events_.Close();
    }

    bool Recording() const { return state_.load() != State::Sealed; }
    bool Tracing() const { return tracing_.load(); }
    void Request(uint32_t cause) { requests_.fetch_or(cause); }
    void Disconnect() { disconnected_ = true; }

    void Record(flight::Sample s, uint32_t session)
    {
      State expected = State::Ready;
      if (!state_.compare_exchange_strong(expected, State::Writing)) return;
      const auto now = Clock::now();
      if (!ring_.size())
      {
        first_ = now;
        session_ = session;
      }
      s.relative_us = uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(now - first_).count());
      s.flags |= requests_.exchange(0);
      if (s.bad_frames) s.flags |= Mismatch;
      if (s.waits_local >= 10 && s.waits_local != UINT16_MAX) s.flags |= Stutter;
      if (s.flags && !cause_) cause_ = s.flags;
      ring_.record(s, s.flags != 0);
      last_.store(now.time_since_epoch().count());
      state_.store(ring_.frozen() ? State::Sealed : State::Ready);
    }

    void Write(std::string_view data, bool event)
    {
      std::lock_guard lock(files_);
      if (!Tracing()) return;
      if (!event && !trace_start_.time_since_epoch().count()) trace_start_ = Clock::now();
      if (trace_start_.time_since_epoch().count() && Clock::now() - trace_start_ > std::chrono::seconds(120))
      {
        trace_.Write("# DROPPED capture expired\n");
        tracing_ = false;
        trace_.Close();
        events_.Close();
        return;
      }
      if (event) events_.Write(data);
      else if (!trace_.Write(data)) tracing_ = false;
    }

  private:
    enum class State { Ready, Writing, Sealed };
    void Watch(std::stop_token token)
    {
      const char* reason = "post_trigger";
      while (state_.load() != State::Sealed)
      {
        const auto last = last_.load();
        const bool stalled = last && Clock::now() - Clock::time_point(Clock::duration(last)) > stall_;
        if (token.stop_requested() || disconnected_ || stalled)
        {
          State expected = State::Ready;
          if (!state_.compare_exchange_strong(expected, State::Sealed))
          {
            std::this_thread::yield();
            continue;
          }
          reason = disconnected_ ? "disconnect" : stalled ? "stall" : "shutdown";
          break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
      }
      ring_.freeze();
      std::string status = std::string("end = \"") + reason + "\"\nsession = " + std::to_string(session_) +
                           "\nfirst_flags = " + std::to_string(cause_) +
                           "\nsamples = " + std::to_string(ring_.size()) + "\n";
      if (!Export(dir_ / "flight.csv", ring_) || !Publish(dir_ / "status.toml", status))
        std::fputs("Could not publish complete co-op recording\n", stderr);
    }

    fs::path dir_;
    std::atomic<State> state_{State::Ready};
    std::atomic<bool> tracing_, disconnected_{false};
    std::atomic<uint32_t> requests_{0};
    std::atomic<Clock::rep> last_{0};
    Clock::time_point first_{}, trace_start_{};
    std::chrono::milliseconds stall_;
    uint32_t session_ = 0, cause_ = 0;
    flight::Ring ring_;
    std::mutex files_;
    BoundedLog trace_, events_;
    std::jthread worker_;
  };
}
