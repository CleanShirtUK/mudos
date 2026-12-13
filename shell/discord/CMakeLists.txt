# mudos-discord: Discord's Social SDK in a helper for mudosd (friends,
# presence, messages). Part of the shell's build, and buildable on its own
# (Mudos Desktop: Qt Core only):  cmake -S shell/discord -B build -DDISCORD_SDK_DIR=...
#
# Discord gives the SDK to developers, so it is not in this repository. Release
# builds (install.sh, install-desktop.sh, build-iso.sh) find it with
# shell/discord/find-sdk and ship libdiscord_partner_sdk.so next to the helper,
# in <prefix>/lib/mudos, so players never install anything. Without the SDK the
# helper is not built and Discord is simply not offered.
cmake_minimum_required(VERSION 3.21)
if(NOT CMAKE_PROJECT_NAME)
    project(mudos-discord LANGUAGES CXX)
    set(CMAKE_CXX_STANDARD 20)
    set(CMAKE_CXX_STANDARD_REQUIRED ON)
    find_package(Qt6 6.5 REQUIRED COMPONENTS Core)
endif()

set(DISCORD_SDK_DIR "/opt/discord-social-sdk" CACHE PATH "Discord Social SDK")
if(EXISTS "${DISCORD_SDK_DIR}/include/discordpp.h" AND EXISTS "${DISCORD_SDK_DIR}/lib/libdiscord_partner_sdk.so")
    message(STATUS "Discord Social SDK found in ${DISCORD_SDK_DIR}: building mudos-discord")
    add_executable(mudos-discord main.cpp)
    target_include_directories(mudos-discord SYSTEM PRIVATE "${DISCORD_SDK_DIR}/include")
    target_link_libraries(mudos-discord PRIVATE Qt6::Core "${DISCORD_SDK_DIR}/lib/libdiscord_partner_sdk.so")
    # Installed as <prefix>/bin/mudos-discord with the SDK in <prefix>/lib/mudos
    # (/usr on a console, ~/.local for Desktop). The SDK's own folder second, so
    # the helper also runs from the build tree.
    set_target_properties(mudos-discord PROPERTIES
        SKIP_BUILD_RPATH OFF BUILD_WITH_INSTALL_RPATH ON
        INSTALL_RPATH "\$ORIGIN/../lib/mudos;${DISCORD_SDK_DIR}/lib")
    install(TARGETS mudos-discord RUNTIME DESTINATION bin)
    install(FILES "${DISCORD_SDK_DIR}/lib/libdiscord_partner_sdk.so" DESTINATION lib/mudos)
else()
    message(STATUS "Discord Social SDK not found in ${DISCORD_SDK_DIR}: no Discord in Friends")
endif()
