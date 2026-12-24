# The shell's C++ parts on their own (run by daemon/tests/test_shell_cpp.py).
cmake_minimum_required(VERSION 3.24)
project(mudos-shell-tests LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 6.8 REQUIRED COMPONENTS Core Gui GuiPrivate Network Qml Quick Test)
find_package(SDL3 REQUIRED CONFIG)
enable_testing()
set(SRC ${CMAKE_CURRENT_SOURCE_DIR}/../../src)

add_executable(tst_backend tst_backend.cpp ${SRC}/backend.cpp ${SRC}/backend.h ${SRC}/gamemodel.cpp ${SRC}/gamemodel.h)
target_include_directories(tst_backend PRIVATE ${SRC})
target_link_libraries(tst_backend PRIVATE Qt6::Core Qt6::Network Qt6::Qml Qt6::Test)
add_test(NAME backend COMMAND tst_backend)
# The same with every answer held back (MUDOS_SLOW_REPLIES, read once).
add_test(NAME backend-slow COMMAND tst_backend answersHeldOverARestart)
set_tests_properties(backend-slow PROPERTIES ENVIRONMENT "MUDOS_SLOW_REPLIES=700")

add_executable(tst_gamepad tst_gamepad.cpp ${SRC}/gamepad.cpp ${SRC}/gamepad.h)
target_include_directories(tst_gamepad PRIVATE ${SRC})
target_link_libraries(tst_gamepad PRIVATE Qt6::Core Qt6::Gui Qt6::GuiPrivate Qt6::Network Qt6::Quick Qt6::Test SDL3::SDL3)
add_test(NAME gamepad COMMAND tst_gamepad)
set_tests_properties(gamepad PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen;MUDOS_NO_GAMEPAD=1;SDL_JOYSTICK_DISABLE_UDEV=1;SDL_JOYSTICK_HIDAPI=0;SDL_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT=0xdead/0xbeef")

add_executable(tst_boot tst_boot.cpp ${SRC}/boot.cpp ${SRC}/boot.h)
target_include_directories(tst_boot PRIVATE ${SRC})
target_link_libraries(tst_boot PRIVATE Qt6::Core Qt6::Qml Qt6::Test)
add_test(NAME boot COMMAND tst_boot)
