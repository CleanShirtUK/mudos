# The shell's C++ parts on their own (run by daemon/tests/test_shell_cpp.py).
cmake_minimum_required(VERSION 3.24)
project(mudos-shell-tests LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 6.8 REQUIRED COMPONENTS Core Network Qml Test)
enable_testing()
set(SRC ${CMAKE_CURRENT_SOURCE_DIR}/../../src)

add_executable(tst_backend tst_backend.cpp ${SRC}/backend.cpp ${SRC}/backend.h ${SRC}/gamemodel.cpp ${SRC}/gamemodel.h)
target_include_directories(tst_backend PRIVATE ${SRC})
target_link_libraries(tst_backend PRIVATE Qt6::Core Qt6::Network Qt6::Qml Qt6::Test)
add_test(NAME backend COMMAND tst_backend)
