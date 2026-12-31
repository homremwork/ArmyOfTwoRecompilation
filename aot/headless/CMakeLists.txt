if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR "The standalone tests target Linux. Leave AO2_HEADLESS off to build the game.")
endif()

find_package(Threads REQUIRED)
set(src "${CMAKE_CURRENT_SOURCE_DIR}/../src")

add_executable(ao2_lobby_server "${src}/lobby_server_main.cpp" "${src}/ea_server.cpp")
target_compile_definitions(ao2_lobby_server PRIVATE AO2_STANDALONE_SERVER)
target_link_libraries(ao2_lobby_server PRIVATE Threads::Threads)

add_library(ao2_link STATIC "${src}/coop_link.cpp")
target_include_directories(ao2_link PUBLIC "${src}")
target_compile_definitions(ao2_link PRIVATE AO2_HEADLESS AO2_STANDALONE_SERVER)
target_link_libraries(ao2_link PUBLIC Threads::Threads)

add_executable(link_test link_test.cpp)
target_link_libraries(link_test PRIVATE ao2_link)
add_test(NAME udp_side_channel COMMAND link_test)
set_tests_properties(udp_side_channel PROPERTIES TIMEOUT 10)

find_package(OpenSSL 3.0 REQUIRED COMPONENTS Crypto)
add_library(ao2_identity STATIC "${src}/identity.cpp" "${src}/identity_openssl.cpp")
target_include_directories(ao2_identity PUBLIC "${src}")
target_compile_definitions(ao2_identity PRIVATE AO2_HEADLESS AO2_STANDALONE_SERVER)
target_link_libraries(ao2_identity PUBLIC OpenSSL::Crypto Threads::Threads)

add_executable(identity_test identity_test.cpp)
target_link_libraries(identity_test PRIVATE ao2_identity)
add_test(NAME identity_roundtrip COMMAND identity_test)
set_tests_properties(identity_roundtrip PROPERTIES TIMEOUT 20)
find_package(Java 17 QUIET COMPONENTS Runtime)
if(Java_FOUND)
    add_test(NAME identity_interop
        COMMAND "${Java_JAVA_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/Interop.java" $<TARGET_FILE:identity_test>)
    set_tests_properties(identity_interop PROPERTIES TIMEOUT 60)
endif()

add_executable(wait_test wait_test.cpp)
target_include_directories(wait_test PRIVATE "${src}")
target_link_libraries(wait_test PRIVATE Threads::Threads)
add_test(NAME worker_wait COMMAND wait_test)
set_tests_properties(worker_wait PROPERTIES TIMEOUT 10)
