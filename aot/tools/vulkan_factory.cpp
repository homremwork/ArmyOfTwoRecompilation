// No guest and no window. The production loader checks the ABI before calling
// the factory. Run one plugin per process because both register the same cvars.
#include "vulkan_backend.h"
#include <iostream>

int main(int argc, char** argv) {
  if (argc != 2 || ao2::vulkan::SelectPlugin(argv[1]) != std::string_view(argv[1]))
    return 2;
  auto system = ao2::vulkan::Load(argv[1]);
  if (!system) return 1;
  std::cout << "Created " << argv[1] << " (Vulkan, GPU ABI "
            << rex::system::kGpuPluginAbiVersion << ") without guest setup\n";
}
