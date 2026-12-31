#pragma once

#ifdef _WIN32
#include <windows.h>
#include <cwchar>
#else
#include <rex/system/xthread.h>
#endif

namespace ao2
{
  inline bool IsGameThread()
  {
#ifdef _WIN32
    thread_local int main_thread = -1;
    if (main_thread < 0)
    {
      main_thread = 0;
      PWSTR name = nullptr;
      if (SUCCEEDED(GetThreadDescription(GetCurrentThread(), &name)) && name)
      {
        main_thread = std::wcsstr(name, L"Main XThread") ? 1 : 0;
        LocalFree(name);
      }
    }
    return main_thread == 1;
#else
    // The full SDK name with its handle exceeds Linux's pthread name limit.
    // Ask the currently bound XThread, which can change on a host thread.
    using rex::system::XThread;
    return XThread::IsInThread() && XThread::GetCurrentThread()->main_thread();
#endif
  }
}
