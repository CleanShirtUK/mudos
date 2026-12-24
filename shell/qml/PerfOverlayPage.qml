import QtQuick
import Mudos

// System › Performance overlay: global default detail view (Off / FPS /
// Compact / Detailed / Full). Can also be changed live in any game from Guide.
SubPage {
    id: page
    title: "Performance overlay"
    property var status: ({ installed: false, level: 0, liveLevel: 0, levels: [] })
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() {
        Backend.call("perfoverlay.status", {}, (r, err) => { if (page.answered(err || (r ? "" : qsTr("no answer")))) page.status = r })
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
        title: qsTr("What you will see"),
        about: currentLevel.summary,
        facts: [
            { label: "Overlay", value: page.status.installed ? "Ready" : "Not installed", tone: page.status.installed ? "good" : "warn" },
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
            busy: Busy.about("overlay-default") === String(lvl.id) ? Busy.text("overlay-default") : "",
            action: () => Busy.run("overlay-default", qsTr("Changing to %1…").arg(lvl.name), "perfoverlay.set", { level: lvl.id, liveOnly: false }, r => {
                if (!r) return
                page.status = r
                page.shell.perfOverlay = r
                page.shell.toast("Default overlay: " + lvl.name, "good")
            }, { about: String(lvl.id) })
        }))
    }
}
