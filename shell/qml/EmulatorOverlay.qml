import QtQuick
import Mudos

FocusScope {
    id: root
    property var shell
    property string scope: "game"
    property var rows: shell.emulatorRows
    property bool saving: false
    property string message: "Changes take effect next time you start the game."
    signal closed()

    function change(action, nextScope) {
        if (saving) return
        const id = shell.runningId
        saving = true
        Backend.call("library.emulatorSettings", { gameId: id, scope: nextScope, action: action }, (r, err) => {
            if (id !== shell.runningId) return
            saving = false
            if (err) { message = err; return }
            scope = nextScope
            rows = r
            if (scope === "game") shell.emulatorRows = r
            message = scope === "game" ? "Changes take effect next time you start the game."
                                       : "Applies to games without their own choice, from the next start."
        })
    }
    Keys.onPressed: event => {
        if (Buttons.is(event, Buttons.b)) {
            if (!saving) { shell.refreshEmulatorSettings(); closed() }
            event.accepted = true
        }
    }
    Rectangle { anchors.fill: parent; color: Theme.scrim }
    PanelSurface {
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 24 }
        width: 860
        Column {
            anchors { fill: parent; margins: 48 }
            spacing: 24
            Text {
                text: "Game settings"
                font.family: Theme.displayFont
                font.pixelSize: Theme.textTitle
                color: Theme.text
            }
            Text {
                width: parent.width
                text: root.message
                wrapMode: Text.WordWrap
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                color: Theme.textDim
            }
            MenuList {
                focus: true
                width: parent.width
                items: [{ text: "Change", detail: root.scope === "game" ? "This game" : "System defaults",
                          action: () => root.change("", root.scope === "game" ? "system" : "game") }]
                    .concat(root.rows.map(row => ({ text: row.title, detail: row.value,
                                                    action: () => root.change(row.key, root.scope) })))
                    .concat([{ text: root.scope === "game" ? "Use system defaults" : "Restore Mudos defaults",
                               action: () => root.change("reset", root.scope) }])
            }
        }
        HintBar {
            anchors { right: parent.right; bottom: parent.bottom; margins: 48 }
            hints: [{button: "a", text: "Change"}, {button: "b", text: "Back"}]
        }
    }
}
