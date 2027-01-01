import QtQuick
import Mudos

// Sleeping, restarting and turning off, as rows of a hard-edged menu.
QtObject {
    property var shell
    readonly property var rows: [
        shell && shell.canSuspend ? { key: "sleep", text: qsTr("Sleep now"), action: () => shell.power("system.sleep") } : null,
        { key: "restart", text: qsTr("Restart"), action: () => shell.power("system.restart") },
        { key: "off", text: qsTr("Turn off"), action: () => shell.power("system.powerOff") },
    ].filter(x => x)
}
