// Dispatch the fork's actual kFrameShader using a 4x4 synthetic scene inside
// an 8x8 output. No window, title data, command processor or guest memory.
#include <vulkan/vulkan.hpp>
#include <array>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using Stage = vk::PipelineStageFlagBits;
using Access = vk::AccessFlagBits;
using Usage = vk::ImageUsageFlagBits;
using Layout = vk::ImageLayout;
using Memory = vk::MemoryPropertyFlagBits;
using Type = vk::DescriptorType;
constexpr auto compute = vk::ShaderStageFlagBits::eCompute;
constexpr auto color = vk::ImageAspectFlagBits::eColor;
constexpr auto general = Layout::eGeneral;

struct FrameConstants {
  std::array<float, 4> rect, scale;
  std::array<int32_t, 4> size;
  std::array<float, 4> previous_rect, previous_size;
};
static_assert(sizeof(FrameConstants) == 80);

struct Texture {
  vk::UniqueDeviceMemory memory;
  vk::UniqueImage image;
  vk::UniqueImageView view;
};

int main(int argc, char** argv) try {
  if (argc != 2) throw std::runtime_error("expected kFrameShader.comp.spv");
  std::ifstream input(argv[1], std::ios::binary | std::ios::ate);
  auto bytes = input.tellg();
  if (bytes < 20 || bytes % 4) throw std::runtime_error("invalid SPIR-V size");
  std::vector<uint32_t> code(size_t(bytes) / 4);
  if (!input.seekg(0).read(reinterpret_cast<char*>(code.data()), bytes))
    throw std::runtime_error("shader read failed");
  vk::ApplicationInfo app("AO2 frame probe", 1, nullptr, 0, VK_API_VERSION_1_1);
  auto instance = vk::createInstanceUnique({{}, &app});
  auto devices = instance->enumeratePhysicalDevices();
  if (devices.empty()) throw std::runtime_error("no Vulkan device");
  auto gpu = devices.front();
  auto families = gpu.getQueueFamilyProperties();
  uint32_t family = 0;
  while (family < families.size() && !(families[family].queueFlags & vk::QueueFlagBits::eCompute))
    ++family;
  if (family == families.size()) throw std::runtime_error("no compute queue");
  float priority = 1;
  vk::DeviceQueueCreateInfo queueInfo({}, family, 1, &priority);
  auto device = gpu.createDeviceUnique({{}, queueInfo});
  auto queue = device->getQueue(family, 0);
  auto allocate = [&](vk::MemoryRequirements req, vk::MemoryPropertyFlags flags) {
    auto types = gpu.getMemoryProperties();
    for (uint32_t i = 0; i < types.memoryTypeCount; ++i) {
      if ((req.memoryTypeBits & (1u << i)) && (types.memoryTypes[i].propertyFlags & flags) == flags)
        return device->allocateMemoryUnique({req.size, i});
    }
    throw std::runtime_error("unsuitable memory types");
  };

  auto shader = device->createShaderModuleUnique({{}, size_t(bytes), code.data()});
  auto sampler = device->createSamplerUnique({});
  vk::ImageSubresourceRange range(color, 0, 1, 0, 1);
  std::array<Texture, 6> images;
  std::array<vk::DescriptorSetLayoutBinding, 6> bindings;
  std::array<vk::DescriptorImageInfo, 6> infos;
  for (uint32_t i = 0; i < images.size(); ++i) {
    auto& t = images[i];
    bool sampled = i < 3;
    auto format = (i == 1 || i == 3) ? vk::Format::eR32Sfloat : vk::Format::eR16G16B16A16Sfloat;
    auto usage = sampled ? Usage::eSampled | Usage::eTransferDst : Usage::eStorage | Usage::eTransferSrc;
    uint32_t side = sampled ? 4 : 8;
    t.image = device->createImageUnique({{}, vk::ImageType::e2D, format, {side, side, 1}, 1, 1,
        vk::SampleCountFlagBits::e1, vk::ImageTiling::eOptimal, usage});
    t.memory = allocate(device->getImageMemoryRequirements(*t.image), Memory::eDeviceLocal);
    device->bindImageMemory(*t.image, *t.memory, 0);
    t.view = device->createImageViewUnique({{}, *t.image, vk::ImageViewType::e2D, format, {}, range});
    bindings[i] = vk::DescriptorSetLayoutBinding(i,
        sampled ? Type::eCombinedImageSampler : Type::eStorageImage, 1, compute);
    infos[i] = vk::DescriptorImageInfo(sampled ? *sampler : vk::Sampler{}, *t.view, general);
  }
  auto setLayout = device->createDescriptorSetLayoutUnique({{}, bindings});
  vk::PushConstantRange constants(compute, 0, sizeof(FrameConstants));
  auto layout = device->createPipelineLayoutUnique({{}, *setLayout, constants});
  auto pipeline = device->createComputePipelineUnique({}, {{}, {{}, compute, *shader, "main"}, *layout}).value;
  std::array<vk::DescriptorPoolSize, 2> sizes{{{Type::eCombinedImageSampler, 3}, {Type::eStorageImage, 3}}};
  auto pool = device->createDescriptorPoolUnique({{}, 1, sizes});
  auto set = device->allocateDescriptorSets({*pool, *setLayout}).front();
  for (uint32_t i = 0; i < images.size(); ++i) {
    vk::WriteDescriptorSet write(set, i, 0, 1, bindings[i].descriptorType, &infos[i]);
    device->updateDescriptorSets(write, {});
  }

  constexpr size_t depthSize = 64 * sizeof(float), total = depthSize + 64 * 8;
  vk::UniqueDeviceMemory memory;
  auto buffer = device->createBufferUnique({{}, total, vk::BufferUsageFlagBits::eTransferDst});
  memory = allocate(device->getBufferMemoryRequirements(*buffer), Memory::eHostVisible | Memory::eHostCoherent);
  device->bindBufferMemory(*buffer, *memory, 0);
  auto commands = device->createCommandPoolUnique({{}, family});
  auto cmd = device->allocateCommandBuffers({*commands, vk::CommandBufferLevel::ePrimary, 1}).front();
  cmd.begin({vk::CommandBufferUsageFlagBits::eOneTimeSubmit});
  for (uint32_t i = 0; i < images.size(); ++i) {
    auto image = *images[i].image;
    vk::ImageMemoryBarrier init({}, i < 3 ? Access::eTransferWrite : Access::eShaderWrite,
        Layout::eUndefined, general, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image, range);
    cmd.pipelineBarrier(Stage::eTopOfPipe, Stage::eTransfer | Stage::eComputeShader, {}, {}, {}, init);
    if (i < 3) {
      // The motion texture is constant (+1, -2) in scene pixels.
      std::array<float, 4> value{i == 1 ? 0.25f : 1.f, -2.f, 0.f, 0.f};
      cmd.clearColorImage(image, general, vk::ClearColorValue(value), range);
    }
  }
  auto barrier = [&](Stage src, Stage dst, Access a, Access b) {
    cmd.pipelineBarrier(src, dst, {}, vk::MemoryBarrier(a, b), {}, {});
  };
  barrier(Stage::eTransfer, Stage::eComputeShader, Access::eTransferWrite, Access::eShaderRead);
  cmd.bindPipeline(vk::PipelineBindPoint::eCompute, *pipeline);
  cmd.bindDescriptorSets(vk::PipelineBindPoint::eCompute, *layout, 0, set, {});
  FrameConstants data{{2,2,4,4}, {1,1,1,0}, {4,4,8,8}, {2,2,4,4}, {4,4,0,0}};
  cmd.pushConstants(*layout, compute, 0, sizeof(data), &data);
  cmd.dispatch(1,1,1);
  barrier(Stage::eComputeShader, Stage::eTransfer, Access::eShaderWrite, Access::eTransferRead);
  for (int i = 3; i <= 4; ++i) {
    vk::BufferImageCopy copy(i == 3 ? 0 : depthSize, 0, 0, {color,0,0,1}, {}, {8,8,1});
    cmd.copyImageToBuffer(*images[i].image, general, *buffer, copy);
  }
  barrier(Stage::eTransfer, Stage::eHost, Access::eTransferWrite, Access::eHostRead);
  cmd.end();
  vk::SubmitInfo submit({}, {}, cmd);
  queue.submit(submit);
  queue.waitIdle();
  auto* mapped = static_cast<const std::byte*>(device->mapMemory(*memory, 0, total));
  int errors = 0;
  for (int i = 0; i < 64; ++i) {
    int x = i%8, y = i/8;
    bool inside = x >= 2 && x < 6 && y >= 2 && y < 6;
    float depth;
    std::array<uint16_t,4> motion;
    std::memcpy(&depth, mapped + i*4, 4);
    std::memcpy(motion.data(), mapped + depthSize + i*8, 8);
    if (depth != (inside ? 0.25f : 1.f) || motion[0] != (inside ? 0x3c00 : 0) ||
        motion[1] != (inside ? 0xc000 : 0) || motion[2] || motion[3]) ++errors;
  }
  device->unmapMemory(*memory);
  std::cout << gpu.getProperties().deviceName.data() << " | kFrameShader: 16 scene pixels, "
            << "48 border pixels, " << errors << " depth/motion mismatches\n";
  return errors != 0;
} catch (const std::exception& e) {
  std::cerr << e.what() << '\n';
  return 1;
}
