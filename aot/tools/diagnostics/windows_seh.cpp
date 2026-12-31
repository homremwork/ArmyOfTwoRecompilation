// Isolated Windows probe for a direct, faulting load in the actual SDK scope.
// Run in a disposable process on Windows. The normal path never returns data.
#include <windows.h>
#include <rex/platform/exceptions.h>

static __declspec(noinline) int ReadGuardPage(const volatile unsigned char* address)
{
  SEH_TRY {
    const unsigned char value = *address;
    return value + 1;
  } SEH_CATCH_ALL {
    const auto& state = rex::platform::seh_thread_state();
    return state.code == EXCEPTION_ACCESS_VIOLATION && state.info[0] == 0 &&
                   state.info[1] == reinterpret_cast<uintptr_t>(address)
               ? 0
               : 2;
  } SEH_END
}

int main()
{
  SetErrorMode(SEM_NOGPFAULTERRORBOX | SEM_FAILCRITICALERRORS);
  rex::initialize_seh();
  rex::initialize_seh_thread();
  void* page = VirtualAlloc(nullptr, 4096, MEM_RESERVE | MEM_COMMIT, PAGE_NOACCESS);
  if (!page) return 3;
  const int status = ReadGuardPage(static_cast<const volatile unsigned char*>(page));
  if (!VirtualFree(page, 0, MEM_RELEASE)) return 4;
  return status;
}
