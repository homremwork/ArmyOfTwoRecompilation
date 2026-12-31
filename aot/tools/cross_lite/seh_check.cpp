// Windows host smoke check. No translated instructions or title assets.
#include <windows.h>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdio>

extern bool Ao2DirectMathEnabled() noexcept;
extern float Ao2DetLog2Canary(float) noexcept;

constexpr DWORD kTest = 0xE0420055u;

static __declspec(noinline) bool seh() {
  __try {
    RaiseException(kTest, 0, 0, nullptr);
  } __except(GetExceptionCode() == kTest ? EXCEPTION_EXECUTE_HANDLER : EXCEPTION_CONTINUE_SEARCH) {
    return true;
  }
  return false;
}

static __declspec(noinline) bool cpp_catch() {
  try {
    throw 19;
  } catch (int value) {
    return value == 19;
  }
}

// Keep a real C runtime import so the existing Windows startup hook in
// det_log2.cpp can redirect it. Compare the resulting single-precision bits.
static __declspec(noinline) float runtime_log(float a) { return log2f(a); }

int main() {
  if (!seh() || !cpp_catch()) return 1;
  if (!Ao2DirectMathEnabled()) return 2;
  for (uint32_t i = 1; i <= 4096; ++i) {
    const float a = i * 0.0009765625f;
    if (std::bit_cast<uint32_t>(runtime_log(a)) != std::bit_cast<uint32_t>(Ao2DetLog2Canary(a)))
      return 3;
  }
  std::puts("PASS SEH C++ catch and log2f import");
}
