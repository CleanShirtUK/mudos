import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game.
FocusScope {
    id: root
    property var shell
    property var game: ({})

    // Frame generation the game started with, changed live from here.
    property var frameGen: null
    onActiveFocusChanged: if (activeFocus) {
        menu.currentIndex = 0
        Backend.call("framegen.status", {}, (r, err) => {
            root.frameGen = !err && r.running && r.running.active ? r : null
        })
    }
    function nextMultiplier() {
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        const next = list[(list.indexOf(now) + 1) % list.length]
        Backend.call("framegen.set", { multiplier: next }, (r, err) => {
            if (err) root.shell.toast(err, "bad")
            else root.frameGen = r
        })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
    }

    Rectangle {   // scrim fades the game behind, panel itself is solid for legibility
        anchors.fill: parent
        color: Theme.scrim
    }
    Glass {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 24 }
        width: 640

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
                    font.family: Theme.displayFont
                    font.capitalization: Theme.displayCaps
                    font.letterSpacing: Theme.displaySpacing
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
                    root.frameGen
                        ? { text: "Frame generation: " + root.frameGen.running.settings.multiplier + "×",
                            subtitle: "A changes it, live", action: () => root.nextMultiplier() }
                        : null,
                    Gamepad.mouseMode
                        ? { text: "Controller as mouse: on", subtitle: "Back to normal controls",
                            action: () => { Gamepad.mouseMode = false; root.shell.resumeGame() } }
                        : { text: "Controller as mouse", subtitle: "For game menus: stick moves, A clicks",
                            action: () => { Gamepad.mouseMode = true; root.shell.resumeGame() } },
                    { text: "Home", subtitle: "The game stays paused", action: () => root.shell.goHome() },
                    { text: "Quit game", danger: true, action: () => root.shell.quitGame() },
                ].filter(x => x)
            }
        }
        HintBar {
            anchors { left: parent.left; bottom: parent.bottom; margins: 56 }
            hints: [{ button: "a", text: "Select" }, { button: "b", text: "Resume" }]
        }
    }
}
