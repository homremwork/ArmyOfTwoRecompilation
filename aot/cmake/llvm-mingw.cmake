# Cross compile with the Linux-hosted UCRT distribution of LLVM-MinGW.
# The prefixed compiler *names* dispatch to the right triple. Do not realpath
# a compiler symlink or set a global --sysroot for the Linux driver.
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR AMD64)
list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES AO2_LLVM_MINGW)
if(NOT IS_ABSOLUTE "${AO2_LLVM_MINGW}" OR
   NOT EXISTS "${AO2_LLVM_MINGW}/bin/x86_64-w64-mingw32-clang++")
    message(FATAL_ERROR "Specify the absolute LLVM-MinGW UCRT root in AO2_LLVM_MINGW")
endif()
set(_prefix "${AO2_LLVM_MINGW}/bin/x86_64-w64-mingw32")
set(CMAKE_C_COMPILER "${_prefix}-clang")
set(CMAKE_CXX_COMPILER "${_prefix}-clang++")
set(CMAKE_RC_COMPILER "${_prefix}-windres")
set(CMAKE_AR "${AO2_LLVM_MINGW}/bin/llvm-ar")
set(CMAKE_RANLIB "${AO2_LLVM_MINGW}/bin/llvm-ranlib")
set(CMAKE_CXX_FLAGS_INIT "-fms-extensions -march=x86-64-v2")
set(CMAKE_C_FLAGS_INIT "-march=x86-64-v2")
set(CMAKE_FIND_ROOT_PATH "${AO2_LLVM_MINGW}/x86_64-w64-mingw32")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
