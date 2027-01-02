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
pkg_check_modules(PULSE REQUIRED IMPORTED_TARGET libpulse)

qt_standard_project_setup(REQUIRES 6.8)

# For daemon/tests/test_shell_load.py: the same shell, but it loads each QML
# file in turn, says what is wrong and ends. Never for a console.
option(MUDOS_LOAD_TEST "Build the QML load test instead of the shell" OFF)
set(MUDOS_MAIN src/main.cpp)
set(MUDOS_QML_CACHE)
if(MUDOS_LOAD_TEST)
    set(MUDOS_MAIN tests/cpp/tst_load.cpp)
    set(MUDOS_QML_CACHE NO_CACHEGEN)      # quicker to build
endif()

qt_add_executable(mudos-shell
    ${MUDOS_MAIN}
    src/artprovider.cpp src/artprovider.h
    src/backend.cpp src/backend.h
    src/boot.cpp src/boot.h
    src/gamemodel.cpp src/gamemodel.h
    src/gamepad.cpp src/gamepad.h
    src/gamescope.cpp src/gamescope.h
    src/qrprovider.cpp src/qrprovider.h
    src/regional.cpp src/regional.h
    src/requestheaders.cpp src/requestheaders.h
    src/soundplayer.cpp src/soundplayer.h
    src/themes.cpp src/themes.h
)

target_include_directories(mudos-shell PRIVATE src)

file(GLOB_RECURSE QML_FILES CONFIGURE_DEPENDS RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} qml/*.qml qml/*.js)
file(GLOB_RECURSE ASSET_FILES CONFIGURE_DEPENDS RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} assets/* themes/* icons/*)
set_source_files_properties(qml/Theme.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Buttons.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Format.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Ui.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Busy.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Sources.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Motion.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Sounds.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Panes.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Web.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Nav.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
set_source_files_properties(qml/Placeholders.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)

qt_add_qml_module(mudos-shell
    URI Mudos
    VERSION 1.0
    ${MUDOS_QML_CACHE}
    QML_FILES ${QML_FILES}
    RESOURCES ${ASSET_FILES}
)

# Build catalogues when translations are present. English lives in the source.
file(GLOB MUDOS_TRANSLATIONS CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/i18n/qml_*.ts")
if(MUDOS_TRANSLATIONS)
    find_package(Qt6 6.8 REQUIRED COMPONENTS LinguistTools)
    qt_add_translations(TARGETS mudos-shell TS_FILES ${MUDOS_TRANSLATIONS}
        RESOURCE_PREFIX /qt/qml/Mudos/i18n
        LRELEASE_OPTIONS -nounfinished)
endif()

# Effects the themes draw with (wave light, refraction), compiled for every
# graphics API: qrc:/shaders/<name>.qsb
file(GLOB SHADER_FILES CONFIGURE_DEPENDS RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} shaders/*.frag shaders/*.vert)
qt_add_shaders(mudos-shell "mudos_shaders"
    PREFIX "/"
    FILES ${SHADER_FILES}
)

target_link_libraries(mudos-shell PRIVATE
    Qt6::Core Qt6::Gui Qt6::GuiPrivate Qt6::Network Qt6::Quick Qt6::QuickControls2 Qt6::Svg
    Qt6::WebEngineCore Qt6::WebEngineQuick SDL3::SDL3 PkgConfig::XCB PkgConfig::QRENCODE PkgConfig::PULSE)

target_compile_definitions(mudos-shell PRIVATE MUDOS_VERSION="${PROJECT_VERSION}")

install(TARGETS mudos-shell RUNTIME DESTINATION bin)

# Discord's Social SDK in a helper for mudosd: see discord/CMakeLists.txt.
add_subdirectory(discord)
