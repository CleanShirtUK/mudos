import QtQuick
import Mudos

// In a game: a sheet of silver slides in from the left over the dimmed
// picture, as on the original: a band across its top with the time, its
// rows, a band at its foot with the buttons, and its curved edge carrying the
// game's name and a ring of light. Its categories are along the top, turned
// with the triggers or the bumpers; it opens on Resume, and B goes back to the
// game from anywhere in it.
FocusScope {
    id: root
    readonly property bool hasHints: true   // on its own band (GuideMenu adds none)
    readonly property bool wholeScreen: true
    property var shell
    property var game: ({})
    property var askQuit: null              // GuideMenu's questions
    property var askPower: null
    property var askRestart: null
    property var ask: null
    property var frameGen: null             // what the game started with, changed live from here
    property alias settings: emulator
    property alias controls: controls
    readonly property var names: ({ friends: "friends", quickSettings: "quick", achievements: "achievements", controls: "controls", emulator: "game" })
    readonly property real sheet: 1060
    readonly property real strip: 62
    readonly property real bulge: 34

    function reset() {
        controls.editing = false
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err ? r : null })
        view.open("game", "resume")
        view.forceActiveFocus()
        if (Motion.reduced) out = 0; else slide.restart()
    }
    function openPart(name) {
        view.open(names[name] || "game", name === "emulator" ? "settings" : "")
        view.forceActiveFocus()
    }
    property real out: 0                    // 1: still off the screen
    NumberAnimation { id: slide; target: root; property: "out"; from: 1; to: 0; duration: Motion.ms(260); easing.type: Easing.OutCubic }
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (Nav.isSide(event)) event.accepted = true       // (the blades are behind it)
        else if (event.key === Buttons.lb || event.key === Buttons.rb) {
            if (!event.isAutoRepeat) view.turn(event.key === Buttons.lb ? -1 : 1)
            event.accepted = true
        }
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim; visible: !controls.editing; opacity: 1 - root.out }
    Item {
        visible: !controls.editing
        x: -root.out * (root.sheet + root.strip + 40)
        width: root.sheet
        height: parent.height
        BladePage {
            width: root.sheet + 80; height: parent.height
            tint: "#c9ccce"; swirl: 0
            sideR: root.sheet; rightBow: -root.bulge
        }
        BladeEdge {
            inner: root.sheet + root.strip - 8
            reach: root.strip + root.bulge + 60
            height: parent.height
            strip: root.strip
            bulge: root.bulge
            alone: true
            glow: "#9aa0a3"
            tabTop: 210; tabEnd: height * 0.66
            label: root.game.title || ""
            labelSize: 28
        }
        Rectangle {   // the ring of light
            x: root.sheet + root.strip * 0.5 - width / 2 - 22; y: 140
            width: 34; height: 34; radius: 17
            color: "transparent"
            border.width: 6; border.color: "#d8dbdc"
            Rectangle { anchors { fill: parent; margins: 1 } radius: 16; color: "transparent"; border.width: 4; border.color: "#6cc23c" }
        }
        PagesView {
            id: view
            anchors { fill: parent; rightMargin: 30 }
            opacity: 1 - Math.min(1, root.out * 3)
            focus: true
            over: true
            side: 72
            tabs: true
            backLeaves: true
            shell: root.shell
            title: root.game.title || ""
            pages: Panes.inGame(!!(root.shell && root.shell.runningAchievements && root.shell.runningAchievements.total))
                .map(p => Object.assign({}, p, { props: Object.assign({}, p.props, p.key === "friends" ? { inGame: true }
                    : p.key === "achievements" ? { gameId: root.shell.runningId } : { guide: root }) }))
        }
        StatusRow { ink: Theme.barText; downloads: false; anchors { right: parent.right; rightMargin: 100 } y: Theme.barHeight - 20 - height }
    }
    // Their rows are drawn by the pages above; what they open (the button and
    // key editors) is drawn here, over the menu.
    EmulatorOverlay { id: emulator; visible: false; enabled: false; shell: root.shell; ask: root.ask }
    GameControlsOverlay {
        id: controls
        anchors.fill: parent
        visible: editing
        enabled: editing
        shell: root.shell
        gameTitle: root.game.title || ""
        function focusMenu() { view.forceActiveFocus() }
        onEditingChanged: if (editing) forceActiveFocus()
    }
}
