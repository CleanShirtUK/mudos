import QtQuick
import Mudos

// Sleeping, restarting and turning off, as rows of a hard-edged menu.
QtObject {
    property var shell
    readonly property var rows: Ui.desktopMode ? [
        { key: "exit", text: qsTr("Exit Big Picture"), action: () => Qt.quit() },
    ] : [
        shell && shell.canSuspend ? { key: "sleep", text: qsTr("Sleep now"), action: () => shell.power("system.sleep") }
            : (shell && shell.canHibernate ? { key: "hibernate", text: qsTr("Hibernate (experimental)"), action: () => shell.power("system.sleep") } : null),
        { key: "restart", text: qsTr("Restart"), action: () => shell.power("system.restart") },
        { key: "off", text: qsTr("Turn off"), action: () => shell.power("system.powerOff") },
    ].filter(x => x)
}
