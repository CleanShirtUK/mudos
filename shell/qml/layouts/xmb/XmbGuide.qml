import QtQuick
import Mudos

// In a game, the cross bar comes down over it: the game's own column first
// (GuideRows, as every layout's Guide has), then power. B goes back to the game.
FocusScope {
    readonly property bool hasHints: true   // none are wanted (GuideMenu adds none)
    id: root
    property var shell
    property var askQuit: () => shell.quitGame()   // GuideMenu's question
    property var game: ({})
    onActiveFocusChanged: if (activeFocus) { bar.closeAll(); bar.cat = 0; rows.refresh() }
    function power(method) { shell.power(method) }

    GuideRows { id: rows; shell: root.shell; askQuit: root.askQuit }
    // The list is made once, and its words are read by the rows (functions):
    // a new list would send the selection back to the top.
    readonly property int many: rows.items.length
    property var column: []
    onManyChanged: make()
    Component.onCompleted: make()
    function make() {
        const at = i => rows.items[i] || ({})
        column = Array.from({ length: many }, (_, i) => ({ id: String(i), title: () => at(i).text, icon: at(i).icon,
            subtitle: () => i === 0 ? root.game.title || "" : at(i).detail || "", enabled: () => at(i).enabled !== false, action: () => at(i).action() }))
    }

    // Over a bright game the menu needs a near-solid backing: the labels sit
    // without boxes of their own.
    Rectangle { anchors.fill: parent; color: Qt.rgba(0.045, 0.045, 0.05, 0.90) }
    XmbBar {
        id: bar
        anchors.fill: parent
        focus: true
        categories: [
            { name: qsTr("Game"), icon: "gamepad", model: root.column },
            { name: qsTr("Power"), icon: "power", model: [
                root.shell && root.shell.canSuspend ? { title: qsTr("Sleep"), icon: "moon", action: () => root.power("system.sleep") } : null,
                { title: qsTr("Restart"), icon: "restart", action: () => root.power("system.restart") },
                { title: qsTr("Turn off"), icon: "power", action: () => root.power("system.powerOff") },
            ].filter(x => x) },
        ]
        onActivated: (e) => { if (e.action) e.action() }
        onLeave: root.shell.resumeGame()
    }
    XmbClock { anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 48 } }
}
