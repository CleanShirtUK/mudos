import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game.
FocusScope {
    id: root
    property var shell
    property var game: ({})

    onActiveFocusChanged: if (activeFocus) menu.currentIndex = 0

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
    }

    Rectangle {   // scrim fades the game behind, panel itself is solid for legibility
        anchors.fill: parent
        color: "#99000000"
    }
    Rectangle {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: 640
        color: Theme.backgroundRaised
        Rectangle { anchors { right: parent.right; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }

        Column {
            anchors { fill: parent; margins: 56; topMargin: 72 }
            spacing: 40
            StatusRow { width: parent.width }
            Column {
                width: parent.width
                spacing: 8
                Text {
                    text: "Now playing"
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
                Text {
                    width: parent.width
                    text: root.game.title || ""
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textTitle
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
            }
            MenuList {
                id: menu
                width: parent.width
                focus: true
                items: [
                    { text: "Resume", action: () => root.shell.resumeGame() },
                    Gamepad.mouseMode
                        ? { text: "Controller as mouse: on", subtitle: "Back to normal controls",
                            action: () => { Gamepad.mouseMode = false; root.shell.resumeGame() } }
                        : { text: "Controller as mouse", subtitle: "For game menus: stick moves, A clicks",
                            action: () => { Gamepad.mouseMode = true; root.shell.resumeGame() } },
                    { text: "Home", subtitle: "The game stays paused", action: () => root.shell.goHome() },
                    { text: "Quit game", danger: true, action: () => root.shell.quitGame() },
                ]
            }
        }
        HintBar {
            anchors { left: parent.left; bottom: parent.bottom; margins: 56 }
            hints: [{ button: "a", text: "Select" }, { button: "b", text: "Resume" }]
        }
    }
}
