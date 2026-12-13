cmake_minimum_required(VERSION 3.24)
project(mudos-shell VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 6.8 REQUIRED COMPONENTS Core Gui GuiPrivate Network Quick QuickControls2 Svg WebEngineCore WebEngineQuick ShaderTools)
find_package(SDL3 REQUIRED CONFIG)
find_package(PkgConfig REQUIRED)
pkg_check_modules(XCB REQUIRED IMPORTED_TARGET xcb xcb-xtest xcb-keysyms)
pkg_check_modules(QRENCODE REQUIRED IMPORTED_TARGET libqrencode)

qt_standard_project_setup(REQUIRES 6.8)

qt_add_executable(mudos-shell
    src/main.cpp
    src/backend.cpp src/backend.h
    src/boot.cpp src/boot.h
    src/gamemodel.cpp src/gamemodel.h
    src/gamepad.cpp src/gamepad.h
    src/gamescope.cpp src/gamescope.h
    src/qrprovider.cpp src/qrprovider.h
    src/requestheaders.cpp src/requestheaders.h
    src/themes.cpp src/themes.h
)

target_include_directories(mudos-shell PRIVATE src)

file(GLOB_RECURSE QML_FILES RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} qml/*.qml qml/*.js)
file(GLOB_RECURSE ASSET_FILES RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} assets/* themes/* icons/*)
set_source_files_properties(qml/Theme.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Buttons.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Format.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Ui.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Sources.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)

qt_add_qml_module(mudos-shell
    URI Mudos
    VERSION 1.0
    QML_FILES ${QML_FILES}
    RESOURCES ${ASSET_FILES}
)

# Effects the themes draw with (wave light, refraction), compiled for every
# graphics API: qrc:/shaders/<name>.qsb
file(GLOB SHADER_FILES RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} shaders/*.frag shaders/*.vert)
qt_add_shaders(mudos-shell "mudos_shaders"
    PREFIX "/"
    FILES ${SHADER_FILES}
)

target_link_libraries(mudos-shell PRIVATE
    Qt6::Core Qt6::Gui Qt6::GuiPrivate Qt6::Network Qt6::Quick Qt6::QuickControls2 Qt6::Svg
    Qt6::WebEngineCore Qt6::WebEngineQuick SDL3::SDL3 PkgConfig::XCB PkgConfig::QRENCODE)

target_compile_definitions(mudos-shell PRIVATE MUDOS_VERSION="${PROJECT_VERSION}")

install(TARGETS mudos-shell RUNTIME DESTINATION bin)

# Discord's Social SDK in a helper for mudosd (friends, presence, messages).
# Discord gives the SDK to each developer, so it is not in this repository:
# built only where it has been installed (by default /opt/discord-social-sdk,
# with include/discordpp.h and lib/libdiscord_partner_sdk.so).
set(DISCORD_SDK_DIR "/opt/discord-social-sdk" CACHE PATH "Discord Social SDK")
if(EXISTS "${DISCORD_SDK_DIR}/include/discordpp.h" AND EXISTS "${DISCORD_SDK_DIR}/lib/libdiscord_partner_sdk.so")
    message(STATUS "Discord Social SDK found: building mudos-discord")
    add_executable(mudos-discord discord/main.cpp)
    target_include_directories(mudos-discord SYSTEM PRIVATE "${DISCORD_SDK_DIR}/include")
    target_link_libraries(mudos-discord PRIVATE Qt6::Core "${DISCORD_SDK_DIR}/lib/libdiscord_partner_sdk.so")
    set_target_properties(mudos-discord PROPERTIES
        BUILD_RPATH "${DISCORD_SDK_DIR}/lib" INSTALL_RPATH "${DISCORD_SDK_DIR}/lib")
    install(TARGETS mudos-discord RUNTIME DESTINATION bin)
else()
    message(STATUS "Discord Social SDK not found in ${DISCORD_SDK_DIR}: no Discord in Friends")
endif()
