import QtQuick
import Mudos

// In a game, small blades slide in from the left over it: the game's, then
// power. The bumpers flip them; B goes back to the game.
FocusScope {
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
    onActiveFocusChanged: if (activeFocus) {
        stack.flip(0)
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running && r.running.active ? r : null })
    }
    function nextMultiplier() {
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: list[(list.indexOf(now) + 1) % list.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    function power(method) { Backend.call(method, {}, (r, error) => { if (error) shell.toast(error, "bad") }) }
    readonly property var colors: (Theme.t.blades || {}).colors || ["#6cae2a", "#1d97c4", "#ee8f17", "#8657cc", "#7f8a96"]

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (event.key === Buttons.lb) { stack.flip(stack.current - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { stack.flip(stack.current + 1); event.accepted = true }
    }
    Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.45) }
    BladeStack {
        id: stack
        focus: true
        x: -6; y: 60
        width: 820; height: parent.height - 120
        blades: [
            { name: root.game.title || "Game", color: root.colors[0], component: gameBlade },
            { name: "Power", color: root.colors[4], component: powerBlade },
        ]
    }
    Component {
        id: gameBlade
        FocusScope {
            MenuList {
                focus: true
                x: 52; y: 130; width: parent.width - 104
                items: [
                    { text: "Resume", action: () => root.shell.resumeGame() },
                    root.frameGen ? { text: "Frame generation: " + root.frameGen.running.settings.multiplier + "×",
                                      subtitle: "A changes it, live", action: () => root.nextMultiplier() } : null,
                    Gamepad.mouseMode
                        ? { text: "Controller as mouse: on", subtitle: "Back to normal controls",
                            action: () => { Gamepad.mouseMode = false; root.shell.resumeGame() } }
                        : { text: "Controller as mouse", subtitle: "For game menus: stick moves, A clicks",
                            action: () => { Gamepad.mouseMode = true; root.shell.resumeGame() } },
                    { text: "Home", subtitle: "The game stays paused", action: () => root.shell.goHome() },
                    { text: "Quit game", danger: true, action: () => root.shell.quitGame() },
                ].filter(x => x)
            }
            HintBar {
                anchors { left: parent.left; bottom: parent.bottom; margins: 48 }
                hints: [{ button: "a", text: "Select" }, { button: "b", text: "Resume" }]
            }
        }
    }
    Component {
        id: powerBlade
        FocusScope {
            MenuList {
                focus: true
                x: 52; y: 130; width: parent.width - 104
                items: [
                    { text: "Sleep", action: () => root.power("system.sleep") },
                    { text: "Restart", action: () => root.power("system.restart") },
                    { text: "Turn off", action: () => root.power("system.powerOff") },
                ]
            }
        }
    }
}
