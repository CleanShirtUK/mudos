# Console shell

The console is a Qt 6.8+ Quick/QML application with a C++20 core, built into `mudos-shell`. The normal console session starts it inside Gamescope. It exchanges JSON-RPC with `mudosd` over a local socket and presents the library, overlays, controller interaction, account flows and recovery UI.

## C++ integration

| File | Responsibility |
| --- | --- |
| `src/main.cpp` | Registers the application environment and QML engine, artwork cache, QR image provider and C++ singletons. Selects `Main.qml` or `RecoveryMain.qml` with `--recovery`. |
| `src/backend.cpp` / `gamemodel.cpp` | QLocalSocket-based JSON-RPC client, reconnect, requests and notifications, game/provider/job state and incremental model changes. |
| `src/gamepad.cpp` | SDL3 player detection, button labels, Guide handling and keyboard/mouse profile injection. |
| `src/gamescope.cpp` | XCB window selection, focus and overlay handoff, pointer/keyboard events, modal focus recovery. |
| `src/boot.cpp` | Boot/recovery state, console session and approved helper calls, snapshot/restart actions. |
| `src/requestheaders.cpp` | QWebEngine request-header interception and scoped cookie captures for account flows. |
| `src/themes.cpp` / `regional.cpp` | Theme loading, theme-selection settings and locale preferences. |

## QML, themes and localization

- `qml/Main.qml` coordinates screens, navigation stack, game state and overlays. `HomePage.qml` loads the active theme's layout, and shared pages implement common interactions such as `GameDetailPage.qml`, `AvailableTab.qml`, `SystemTab.qml`, and `GuideMenu.qml`.
- `qml/layouts/` includes Liquid, Blades and other layouts. `themes/` contains built-in theme manifests and assets. `Theme.qml` exposes theme properties and selects layout components. `Ui.qml` shares presentation state. Use the theme's shared components rather than hard-coded style choices where practical.
- `shaders/` contains fragment/vertex effects compiled by `qt_add_shaders`. QML uses the compiled resources at `qrc:/shaders/` for visual effects. A live GPU can render differently from an offscreen preview.
- Wrap new user-facing strings in `qsTr()` and format dates, time, numbers, temperatures and byte counts with `Format.qml`. Translation catalogues under `i18n/`, when present, are built into the resources.

## Build and run

Use the root development helper to keep logs concise.

```sh
./tools/dev.sh build-shell
./tools/dev.sh build-shell reconfigure
```

Equivalent commands when the helper is unavailable:

```sh
cmake -S shell -B shell/build -G Ninja
cmake --build shell/build
```

**Important.** CMake discovers QML and assets through `file(GLOB_RECURSE ...)`. When adding or removing a QML file, re-run CMake before Ninja on every build checkout, including the console's source tree. Missing resource registrations can crash the shell at startup.

Qt components needed are Core, Gui/GuiPrivate, Network, Quick, QuickControls2, Svg, WebEngineCore, WebEngineQuick and ShaderTools. Also install SDL3, XCB with XTEST/keysyms, libqrencode and pkg-config. Discord's Social SDK helper is optional (`shell/discord/`).

## Read-only screenshot previews

The preview mode is used to capture the documentation screenshots from the real shell without launching or modifying games. Give it a separate configuration directory and a fake-daemon socket with sample JSON-RPC responses. Never use the production console's account tokens for a screenshot. From a built checkout, for example:

```sh
mkdir -p /tmp/mudos-preview-shots
MUDOS_READONLY=1 MUDOS_SOCKET=/tmp/mudos-preview.sock \
  MUDOS_NO_GAMEPAD=1 QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=rhi \
  MUDOS_PREVIEW_SHOTS=/tmp/mudos-preview-shots \
  MUDOS_PREVIEW_SEQ='[{"tab":0,"name":"home"},{"tab":1,"name":"library"}]' \
  shell/build/mudos-shell
```

`MUDOS_PREVIEW_SEQ` is a JSON array. Each step can specify `tab`, `open`, `props`, `guide`, `power`, `toast`, or a `call` with `args` as implemented in `Main.qml`. `MUDOS_PREVIEW_STEP_MS` controls the interval, and `MUDOS_PREVIEW_BACKDROP` accepts a local game screenshot for Guide previews. `MUDOS_PREVIEW_SHOTS` saves each window grab as a numbered PNG. Use an offscreen screen configured for 1920×1080 when capturing documentation. Stop the preview after the sequence finishes. The backend's read-only allow-list can prevent some normal page initialization calls, so supply harmless sample properties to those pages when needed.

For screenshot coverage and pending hardware captures, see [the screenshot checklist](../docs-site/SCREENSHOTS_TODO.md). The console's separate daemon depends on the [provider interface](../daemon/README.md).
