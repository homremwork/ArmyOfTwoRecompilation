#pragma once

#ifdef _WIN32
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace ao2::host
{
  // Resolve optional C input exports from the matching, already loaded runtime.
  template <typename Fn>
  Fn RuntimeSymbol(const char *name)
  {
#ifdef _WIN32
    HMODULE runtime = GetModuleHandleW(L"rexruntime.dll");
    return runtime ? reinterpret_cast<Fn>(GetProcAddress(runtime, name)) : nullptr;
#else
    return reinterpret_cast<Fn>(dlsym(RTLD_DEFAULT, name));
#endif
  }
}
