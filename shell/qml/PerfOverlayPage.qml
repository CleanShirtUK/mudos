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

    readonly property var levels: [qsTr("Off"), qsTr("FPS"), qsTr("Compact"), qsTr("Detailed"), qsTr("Full")]
        .map((name, id) => ({ id: id, name: name }))

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        items: page.levels.map(lvl => ({
            text: lvl.name,
            inUse: page.status.level === lvl.id,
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
