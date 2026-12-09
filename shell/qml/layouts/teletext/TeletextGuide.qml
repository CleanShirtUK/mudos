import QtQuick
import Mudos

// In a game: a boxed teletext page over the picture, the way subtitles and
// newsflashes sat in a black box on the programme.
FocusScope {
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
    property int sel: 0
    onActiveFocusChanged: if (activeFocus) {
        sel = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running && r.running.active ? r : null })
    }
    function nextMultiplier() {
        const l = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: l[(l.indexOf(now) + 1) % l.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    readonly property var items: [
        { text: "Resume", action: () => root.shell.resumeGame() },
        { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
        root.frameGen ? { text: "Frame generation " + root.frameGen.running.settings.multiplier + "x", action: () => root.nextMultiplier() } : null,
        Gamepad.mouseMode ? { text: "Controller as mouse: ON", action: () => { Gamepad.mouseMode = false; root.shell.resumeGame() } }
                          : { text: "Controller as mouse", action: () => { Gamepad.mouseMode = true; root.shell.resumeGame() } },
        { text: "Home (game stays paused)", action: () => root.shell.goHome() },
        { text: "Quit game", action: () => root.shell.quitGame() },
    ].filter(x => x)
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) shell.resumeGame()
        else if (event.key === Qt.Key_Up) sel = Math.max(0, sel - 1)
        else if (event.key === Qt.Key_Down) sel = Math.min(items.length - 1, sel + 1)
        else if (Buttons.is(event, Buttons.a)) items[sel].action()
        else return
        event.accepted = true
    }
    TeletextScreen {
        boxed: true
        Rectangle { x: 20; y: 280; width: 440; height: 200; color: "black" }
        TT { col: 3; row: 14; text: "P888 NOW PLAYING"; fg: "#ffff00" }
        TT { col: 3; row: 15; text: (root.game.title || "").toUpperCase().slice(0, 40); fg: "#00ff00" }
        Repeater {
            model: root.items
            TT {
                required property var modelData
                required property int index
                col: 3; row: 17 + index; span: 40
                text: (index === root.sel ? ">" : " ") + modelData.text
                fg: index === root.sel ? "#ffff00" : "#ffffff"
                bg: index === root.sel ? "#0000ff" : "transparent"
            }
        }
        TT { col: 3; row: 23; text: "Back"; fg: "#ff0000" }
        TT { col: 15; row: 23; text: "Select"; fg: "#00ff00" }
    }
}
