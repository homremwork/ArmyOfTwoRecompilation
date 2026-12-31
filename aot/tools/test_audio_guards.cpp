// On Linux run aot/tools/audio_linux.sh. Windows uses the release SDK on
// PATH. Only the guest callees and UE class lookup are stubbed.
// Inaccessible guest pages stay reserved, as in a dump.
#ifdef _WIN32
#include <windows.h>
#else
#include <sys/mman.h>
#include <unistd.h>
#endif
#include <rex/ppc.h>
#include <bit>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "../src/ue3_reflect.h"

extern "C" REX_FUNC(sub_82C1E700);
extern "C" REX_FUNC(sub_82531730);
static int calls, collections;
extern "C" REX_FUNC(__imp__sub_82C1E700) { ++calls; ctx.r3.u64 = 123; }
extern "C" REX_FUNC(__imp__sub_82531730) { ++collections; }
namespace ao2::ue3
{
  uint32_t FindClass(const uint8_t *, const char *) { return 1; }
  bool IsA(const uint8_t *, uint32_t, uint32_t) { return true; }
}

// Keep these checks enabled even when the SDK Release flags define NDEBUG.
#define CHECK(expression) do { if (!(expression)) { \
  std::fprintf(stderr, "check failed at line %d: %s\n", __LINE__, #expression); std::abort(); \
} } while (false)

int main()
{
  constexpr size_t reserved = 0x84000000;
#ifdef _WIN32
  auto base = static_cast<uint8_t *>(VirtualAlloc(nullptr, reserved, MEM_RESERVE, PAGE_NOACCESS));
  CHECK(base);
#else
  const auto page_size = sysconf(_SC_PAGESIZE);
  CHECK(page_size > 0);
  auto base = static_cast<uint8_t *>(mmap(nullptr, reserved, PROT_NONE,
                                          MAP_PRIVATE | MAP_ANONYMOUS, -1, 0));
  CHECK(base != MAP_FAILED);
  auto protect = [&](uint32_t addr, int flags) {
    CHECK(addr + sizeof(uint32_t) <= reserved);
    size_t start = (addr / page_size) * page_size;
    CHECK(mprotect(base + start, addr + sizeof(uint32_t) - start, flags) == 0);
  };
#endif
  auto put = [&](uint32_t addr, uint32_t value) {
#ifdef _WIN32
    auto page = VirtualAlloc(base + addr, 4, MEM_COMMIT, PAGE_READWRITE);
    CHECK(page);
#else
    protect(addr, PROT_READ | PROT_WRITE);
#endif
    value = std::byteswap(value);
    std::memcpy(base + addr, &value, 4);
  };
  PPCContext ctx{};
  put(0x83217B08, 0);
  sub_82C1E700(ctx, base);
  CHECK(ctx.r3.s32 < 0 && calls == 0);
  put(0x83217B08, 0x40000000);
  sub_82C1E700(ctx, base);
  CHECK(ctx.r3.u64 == 123 && calls == 1);

  put(0x831EFCBC, 0x40000000);
  put(0x40000000 + 756, 0x40001000);
  put(0x40001000 + 152, 0x40002000);
  put(0x40002004, 0);
  put(0x831E4E3C, 0x40003000);
  put(0x831E4E40, 2);
  put(0x40003000, 0x40002000);
  put(0x40003004, 0x40005000);
  put(0x40005004, 1);
  put(0x40002000 + 136, 0x40004000);
  put(0x40002000 + 140, 2);
  put(0x40004000, 0x40005000);
  for (auto bad : {0x696E7420u, 0x65206578u})
  {
    put(0x40004000 + 52, bad);
    sub_82531730(ctx, base);
    uint32_t values[14];
    std::memcpy(values, base + 0x40004000, sizeof(values));
    CHECK(values[0] == std::byteswap(0x40005000u) && values[13] == 0);
  }
  CHECK(collections == 2);
#ifdef _WIN32
  CHECK(VirtualFree(base, 0, MEM_RELEASE));
#else
  if (page_size == 4096)
  {
    // A plausible, previously live reference now points to a protected page.
    // The guard must discard it without dereferencing inaccessible memory.
    protect(0x40005004, PROT_NONE);
    sub_82531730(ctx, base);
    uint32_t first;
    std::memcpy(&first, base + 0x40004000, sizeof(first));
    CHECK(first == 0 && collections == 3);
    std::puts("Protected-page listener cleared without a fault");
  }
  CHECK(munmap(base, reserved) == 0);
#endif
  std::puts("Audio startup null/ready and listener valid/stale checks passed");
}
