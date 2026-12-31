cmake_minimum_required(VERSION 3.25)
project(ao2_shader_probe LANGUAGES CXX)
set(REXSDK_DIR "" CACHE PATH "ReXGlue SDK source tree with rexgpu-native")
set(shader_dir "${REXSDK_DIR}/src/graphics/native")
if(NOT EXISTS "${shader_dir}/scene_frames.cpp")
    message(FATAL_ERROR "Pass -DREXSDK_DIR=<native Vulkan fork source>. The 1406e1b SDK lacks rexgpu-native.")
endif()
find_package(Vulkan REQUIRED COMPONENTS glslangValidator)
find_package(Python3 REQUIRED COMPONENTS Interpreter)
find_program(SPIRV_VAL spirv-val REQUIRED)
set(frame "${CMAKE_CURRENT_BINARY_DIR}/kFrameShader.comp.spv")
add_custom_command(OUTPUT "${frame}"
    COMMAND Python3::Interpreter "${CMAKE_CURRENT_SOURCE_DIR}/shaders.py"
            "${shader_dir}" "${Vulkan_GLSLANG_VALIDATOR_EXECUTABLE}" "${SPIRV_VAL}"
    DEPENDS shaders.py "${shader_dir}/scene_frames.cpp" "${shader_dir}/composite.cpp"
            "${shader_dir}/object_motion.cpp" VERBATIM)
add_custom_target(native_shaders DEPENDS "${frame}")
add_executable(frame_probe frame.cpp)
target_compile_features(frame_probe PRIVATE cxx_std_20)
target_link_libraries(frame_probe PRIVATE Vulkan::Vulkan)
add_dependencies(frame_probe native_shaders)
enable_testing()
add_test(NAME native_frame_dispatch COMMAND frame_probe "${frame}")
set_tests_properties(native_frame_dispatch PROPERTIES TIMEOUT 30)
