#pragma once

#ifdef _WIN32
#include <windows.h>
#else
#include <rex/memory/utils.h>
#endif

#include <cstddef>
#include <cstdint>

namespace ao2::guest
{
  struct Region
  {
    const uint8_t *begin;
    const uint8_t *end;
  };

  // Only for inspecting mapped guest storage. Callers cache the region at
  // most for the current scan. A probe cannot pin an object against a free.
  inline bool Query(const uint8_t *p, Region &out)
  {
#ifdef _WIN32
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery(p, &info, sizeof(info)) || info.State != MEM_COMMIT ||
        (info.Protect & (PAGE_NOACCESS | PAGE_GUARD)))
      return false;
    out.begin = static_cast<const uint8_t *>(info.BaseAddress);
    out.end = out.begin + info.RegionSize;
#else
    // Same page-aligned QueryProtect contract as the native Linux port's
    // src/common/ue3/reflect.cpp. Linux returns the length from this page.
    const auto mask = ~(uintptr_t(rex::memory::page_size()) - 1);
    auto *page = reinterpret_cast<uint8_t *>(uintptr_t(p) & mask);
    size_t size = 1;
    auto access = rex::memory::PageAccess::kNoAccess;
    if (!rex::memory::QueryProtect(page, size, access) || access == rex::memory::PageAccess::kNoAccess)
      return false;
    out = {page, page + size};
#endif
    return p >= out.begin && p < out.end;
  }

  inline bool Readable(const uint8_t *p, size_t size)
  {
    Region region;
    return Query(p, region) && size <= size_t(region.end - p);
  }
}
