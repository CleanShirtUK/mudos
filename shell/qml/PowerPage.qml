import QtQuick
import Mudos

// Dedicated fullscreen Power view (for LB/RB navigation in TabsHome and
// Settings > Power in Blades). With a game open, restarting and turning off
// ask first, as the in-game menu does.
SubPage {
    id: page
    title: qsTr("Power")
    zone: Theme.bladed ? "settings" : "power"
    category: "power"
    pane: Theme.bladed ? ({ title: qsTr("Settings"), rows: Panes.settings, at: "power" }) : null
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    function arrive() { menu.currentIndex = 0 }
    function iconFor(key) {
        if (key === "sleep" || key === "hibernate") return "moon"
        if (key === "restart") return "restart"
        if (key === "exit") return "quit"
        return "power"
    }
    PowerRows { id: power; shell: page.shell }
    MenuList {
        id: menu
        focus: true
        anchors.fill: parent
        items: power.rows.map(r => {
            const decorated = Object.assign({}, r, { icon: page.iconFor(r.key) })
            if (r.key === "sleep" || r.key === "hibernate" || !page.shell || page.shell.runningId === "") return decorated
            return Object.assign(decorated, {
                action: () => confirm.ask(qsTr("%1?").arg(r.text), qsTr("Anything you have not saved in the game is lost."), r.text, r.action)
            })
        })
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
