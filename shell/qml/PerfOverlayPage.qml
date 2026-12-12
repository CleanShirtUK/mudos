import QtQuick
import Mudos

// System › Performance overlay: global default detail view (Off / FPS /
// Compact / Detailed / Full). Can also be changed live in any game from Guide.
SubPage {
    id: page
    title: "Performance overlay"
    property var status: ({ installed: false, level: 0, liveLevel: 0, levels: [] })
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    function refresh() {
        Backend.call("perfoverlay.status", {}, (r, err) => { if (!err && r) page.status = r })
    }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "perfoverlay.changed") page.status = params
        }
    }

    readonly property var levels: page.status.levels && page.status.levels.length ? page.status.levels : [
        { id: 0, name: "Off", summary: "No performance overlay shown." },
        { id: 1, name: "FPS", summary: "Minimal FPS counter in the top-left corner." },
        { id: 2, name: "Compact", summary: "Slim top bar with FPS, frametime, CPU/GPU load and temps." },
        { id: 3, name: "Detailed", summary: "FPS, frametime graph, CPU/GPU clocks, power, temps, RAM and VRAM." },
        { id: 4, name: "Full", summary: "Full diagnostics with per-core CPU, VRAM, fan RPM, driver and Vulkan info." },
    ]
    readonly property var currentLevel: levels[menu.currentIndex] || levels[0]

    aside: ({
        title: currentLevel.name,
        about: currentLevel.summary,
        facts: [
            { label: "Default level", value: (levels[page.status.level] || levels[0]).name, tone: page.status.level > 0 ? "good" : "" },
            { label: "MangoHud", value: page.status.installed ? "Installed" : "Not installed", tone: page.status.installed ? "good" : "warn" },
        ],
        note: "Press Guide during any game to switch detail views live without restarting, or override per game under Game Options."
    })
    asideMinHeight: 460

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        rowHeight: 92
        items: page.levels.map(lvl => ({
            text: lvl.name,
            detail: page.status.level === lvl.id ? "Default" : "",
            action: () => Backend.call("perfoverlay.set", { level: lvl.id, liveOnly: false }, (r, err) => {
                if (err) page.shell.toast(err, "bad")
                else if (r) {
                    page.status = r
                    if (page.shell) page.shell.perfOverlay = r
                    page.shell.toast("Default overlay: " + lvl.name, "good")
                }
            })
        }))
    }
}
