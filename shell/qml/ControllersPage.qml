import QtQuick
import Mudos

SubPage {
    title: "Controllers"
    hints: [{ button: "a", text: "Identify" }, { button: "b", text: "Back" }]

    MenuList {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        focus: true
        items: Gamepad.controllers.map(c => ({
            text: c.name,
            subtitle: c.wired ? "Wired or charging" : (c.battery >= 0 ? "Battery " + c.battery + "%" : ""),
            detail: c.player >= 0 ? "Player " + (c.player + 1) : "",
            action: () => Gamepad.rumble(300),
        }))
    }
    Text {
        visible: Gamepad.controllers.length === 0
        anchors.centerIn: parent
        text: "No controllers connected"
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
}
