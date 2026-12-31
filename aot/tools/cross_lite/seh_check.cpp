// Windows host smoke check. No translated instructions or title assets.
#include <windows.h>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

extern bool Ao2DirectMathEnabled() noexcept;
extern float Ao2DetLog2Canary(float) noexcept;

// Keep this call opaque to the optimizer. Under LLVM-MinGW 23.1.8 an
// in-function volatile load can lose its SEH filter entirely at -O2.
extern "C" void ao2_page_read(const void*);
static void* scratch;

static int read_filter(const EXCEPTION_RECORD* record) {
  return record->ExceptionCode == EXCEPTION_ACCESS_VIOLATION &&
         record->NumberParameters >= 2 && record->ExceptionInformation[0] == 0 &&
         record->ExceptionInformation[1] == reinterpret_cast<ULONG_PTR>(scratch)
             ? EXCEPTION_EXECUTE_HANDLER : EXCEPTION_CONTINUE_SEARCH;
}

extern "C" __declspec(noinline) bool ao2_guarded_read(const void* ptr) {
  __try {
    ao2_page_read(ptr);
  } __except(read_filter(GetExceptionInformation()->ExceptionRecord)) {
    return true;
  }
  return false;
}

static LONG WINAPI missed_filter(EXCEPTION_POINTERS*) {
  // An unhandled exception in this disposable test process is a failed check.
  ExitProcess(8);
}

static int page_test() {
  // Allocate just one private page. Windows rounds up the byte count.
  scratch = VirtualAlloc(nullptr, 1, MEM_RESERVE | MEM_COMMIT, PAGE_NOACCESS);
  if (!scratch) return 4;
  const unsigned char readable = 7;
  bool control = ao2_guarded_read(&readable);
  bool caught = ao2_guarded_read(scratch);
  if (!VirtualFree(scratch, 0, MEM_RELEASE)) return 5;
  if (control || !caught) return 6;
  std::puts("PASS readable control and PAGE_NOACCESS read filter");
  return 0;
}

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

int main(int argc, char** argv) {
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
  SetUnhandledExceptionFilter(missed_filter);
  if (argc == 2 && std::strcmp(argv[1], "--page-read") == 0) return page_test();
  if (argc != 1) return 7;
  if (!seh() || !cpp_catch()) return 1;
  if (!Ao2DirectMathEnabled()) return 2;
  for (uint32_t i = 1; i <= 4096; ++i) {
    const float a = i * 0.0009765625f;
    if (std::bit_cast<uint32_t>(runtime_log(a)) != std::bit_cast<uint32_t>(Ao2DetLog2Canary(a)))
      return 3;
  }
  std::puts("PASS SEH C++ catch and log2f import");
}
