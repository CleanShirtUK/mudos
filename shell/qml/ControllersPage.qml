import QtQuick
import Mudos

SubPage {
    id: page
    title: "Controllers"
    hints: [{ button: "a", text: "Identify" }, { button: "b", text: "Back" }]
    readonly property var pads: Gamepad.controllers.slice()
        .sort((a, b) => (a.player < 0 ? 99 : a.player) - (b.player < 0 ? 99 : b.player))
    readonly property var pad: pads[list.currentIndex] || null
    asideMinHeight: list.contentHeight
    aside: pad ? {
        title: pad.name,
        about: pad.player >= 0 ? "Player " + (pad.player + 1) + ": games see it as that player's controller."
                               : "Connected, but not playing: no player slot is free.",
        facts: [
            { label: "Player", value: pad.player >= 0 ? String(pad.player + 1) : "None" },
            { label: "Connection", value: pad.wired ? "Wired or charging" : "Wireless" },
            { label: "Battery", value: pad.battery >= 0 ? pad.battery + "%" : "Not reported",
              tone: !pad.wired && pad.battery >= 0 && pad.battery <= 15 ? "bad" : "" },
        ],
        note: "A makes it rumble, to tell which controller this is." } : null

    MenuList {
        id: list
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        focus: true
        // Player 1 first; controllers without a player slot last.
        items: page.pads.map(c => ({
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
