import QtQuick
import Mudos

// Blades: Settings, Power. (The other hard-edged layouts have it on their bar.)
// With a game open, restarting and turning off ask first, as the in-game menu does.
SubPage {
    id: page
    title: qsTr("Power")
    category: "power"
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    PowerRows { id: power; shell: page.shell }
    MenuList {
        id: menu
        focus: true
        anchors.fill: parent
        items: power.rows.map(r => r.key === "sleep" || !page.shell || page.shell.runningId === "" ? r : Object.assign({}, r, {
            action: () => confirm.ask(qsTr("%1?").arg(r.text), qsTr("Anything you have not saved in the game is lost."), r.text, r.action) }))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
