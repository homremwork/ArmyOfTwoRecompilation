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
