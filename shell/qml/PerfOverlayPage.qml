import QtQuick
import Mudos

// System › Performance overlay: global default detail view (Off / FPS /
// Compact / Detailed / Full). Can also be changed live in any game from Guide.
SubPage {
    id: page
    title: qsTr("Performance overlay")
    property var status: ({ installed: false, level: 0, liveLevel: 0, levels: [] })
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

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

    readonly property var levels: [
        { id: 0, name: qsTr("Off"), summary: qsTr("Nothing is shown while you play.") },
        { id: 1, name: qsTr("FPS"), summary: qsTr("A small number in the corner: how many pictures (frames) the game draws each second.") },
        { id: 2, name: qsTr("Compact"), summary: qsTr("A thin bar along the top: frames a second, how hard the console works, and its temperatures.") },
        { id: 3, name: qsTr("Detailed"), summary: qsTr("Frames a second with a graph, plus speeds, power, temperatures and memory.") },
        { id: 4, name: qsTr("Full"), summary: qsTr("Everything there is, including each processor core, the fan and the graphics driver.") },
    ]
    readonly property var currentLevel: levels[menu.currentIndex] || levels[0]

    aside: ({
        title: qsTr("What you will see"),
        about: currentLevel.summary,
        facts: page.status.installed ? (page.status.liveLevel === undefined || page.status.liveLevel === page.status.level ? []
                                        : [{ label: qsTr("Now"), value: (page.levels[page.status.liveLevel] || {}).name || "" }]) : [{ label: qsTr("Status"), value: qsTr("Not installed"), tone: "warn" }],
        note: qsTr("Games with a setting of their own keep it. The Guide button changes it while you play.")
    })

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        rowHeight: 92
        items: page.levels.map(lvl => ({
            text: lvl.name,
            detail: page.status.level === lvl.id ? qsTr("Default") : "",
            busy: Busy.about("overlay-default") === String(lvl.id) ? Busy.text("overlay-default") : "",
            action: () => Busy.run("overlay-default", qsTr("Changing to %1…").arg(lvl.name), "perfoverlay.set", { level: lvl.id, liveOnly: false }, r => {
                if (!r) return
                page.status = r
                page.shell.perfOverlay = r
                page.shell.toast(qsTr("Performance overlay: %1").arg(lvl.name), "good")
            }, { about: String(lvl.id) })
        }))
    }
}
