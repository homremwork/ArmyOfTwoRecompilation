#include "coop_profile.h"
#include "coop_wait_window.h"
#include "coop_recorder.h"
#include <cassert>
#include <iostream>

using namespace ao2::diagnostics;

static std::string read(const fs::path& path)
{
  std::ifstream input(path, std::ios::binary);
  assert(input);
  return std::string(std::istreambuf_iterator<char>(input), {});
}

static void test_log(const fs::path& root)
{
  BoundedLog log;
  const auto file = root / "synthetic.log";
  log.Open(file, 100);
  const std::string a(50, 'a'), b(50, 'b');
  assert(log.Write(a));
  assert(log.Write(b));
  assert(!log.Write(b));
  assert(!log.Write(a));
  log.Close();
  assert(read(file.string() + ".1") == a);
  assert(read(file).starts_with(b + "# DROPPED"));
  assert(fs::file_size(file) <= 100);
}

static void test_capture(const fs::path& dir, bool trace)
{
  using namespace std::chrono_literals;
  auto writer = std::make_unique<Recorder>(dir, trace);
  for (uint32_t i = 0; i < 5010; ++i)
  {
    flight::Sample s{};
    s.frame = i;
    if (i == 4721) s.bad_frames = 1;
    if (i == 4722) writer->Request(Recorder::Manual);
    writer->Record(s, 7);
  }
  assert(!writer->Recording());
  writer->Write("synthetic event\n", true);
  writer->Write("synthetic trace\n", false);
  writer->Stop();
  assert(fs::exists(dir / "sync_trace.log") == trace);
  assert(fs::exists(dir / "events.log") == trace);
  if (trace) assert(read(dir / "sync_trace.log") == "synthetic trace\n");
  assert(read(dir / "status.toml").find("first_flags = 1") != std::string::npos);
  const auto out = read(dir / "flight.csv");
  assert(std::count(out.begin(), out.end(), '\n') == 4097);
  assert(out.find("\n4721,1,0,") != std::string::npos);
  assert(out.find("\n4841,0,0,") != std::string::npos);
  assert(!fs::exists(dir / "flight.csv.partial"));
  assert(out.size() < 2 * MiB);
}

static void test_end(const fs::path& dir, bool disconnect)
{
  using namespace std::chrono_literals;
  auto writer = std::make_unique<Recorder>(dir, false, disconnect ? 10s : 20ms);
  writer->Record(flight::Sample{}, 123);
  if (disconnect) writer->Disconnect();
  for (int i = 0; i < 200 && writer->Recording(); ++i) std::this_thread::sleep_for(10ms);
  assert(!writer->Recording());
  writer->Stop();
  assert(read(dir / "status.toml").find(disconnect ? "disconnect" : "stall") != std::string::npos);
}

int main()
{
#ifdef NDEBUG
#error Enable assertions for this test
#endif
  const auto root = fs::temp_directory_path() / ("ao2-synthetic-" + std::to_string(Clock::now().time_since_epoch().count()));
  assert(fs::create_directory(root));
  auto run = [&] {
    auto dir = NewRun(root);
    assert(Publish(dir / "capture-v1.toml", "# synthetic\n"));
    return dir;
  };
  auto first = run();
  assert(Publish(first / "unrelated.txt", "keep"));
  using namespace std::chrono_literals;
  WaitWindow window;
  auto t = Clock::now();
  assert(window.Observe(1, 0, true, t) == 0);
  assert(!window.Observe(1, 0, true, t + 10ms));
  assert(window.Observe(1, 0, true, t + 1s) == 1);
  assert(!window.Observe(1, 1, true, t + 1100ms));
  assert(window.Observe(1, 2, false, t + 2s) == 1);
  assert(window.Observe(2, 0, true, t + 2100ms) == 0);
  test_log(root);
  test_capture(first, false);
  test_capture(run(), true);
  test_end(run(), true);
  test_end(run(), false);
  assert(read(first / "unrelated.txt") == "keep");
  assert(!fs::exists(first / "flight.csv"));
  assert(!Publish(root / "absent" / "test", "synthetic"));
  fs::remove_all(root);
  const auto lookup = [](const Key& k) { return std::string(k.play); };
  auto play = Resolve("play", lookup);
  assert(play.errors.empty() && std::count(play.bytes.begin(), play.bytes.end(), '\n') == 26);
  assert(Resolve("trace", lookup).bytes.empty());
  assert(Resolve("invalid", lookup).bytes.empty());
  assert(Resolve("play", [](const Key&) { return std::nullopt; }).bytes.empty());
  std::cout << "synthetic profiles, capped trace, early stop, watchdog, retention and cold export passed\n";
}
