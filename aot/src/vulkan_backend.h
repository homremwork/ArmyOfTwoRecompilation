#pragma once

// The ABI includes virtual interfaces. Stage and load only plugins from the
// runtime's own SDK build. The 1406e1b SDK supplies Xenos, not native.
#include <rex/system/gpu_plugin.h>

namespace ao2::vulkan {
inline const char* SelectPlugin(std::string_view configured) {
#if defined(AO2_HAS_NATIVE_VULKAN)
  if (configured == "native") return "native";
#else
  (void)configured;
#endif
  return "xenos";
}

inline auto Load(std::string_view configured) {
  return rex::system::LoadGpuPlugin(SelectPlugin(configured), "vulkan");
}
}  // namespace ao2::vulkan
