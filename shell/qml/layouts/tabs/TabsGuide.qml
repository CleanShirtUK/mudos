import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game: the same bar
// and panes as every other screen, the game's name over its categories. It
// opens on Resume; B goes back to the game from anywhere in it.
FocusScope {
    id: root
    readonly property bool hasHints: true   // its own HintBar (GuideMenu adds none)
    readonly property bool wholeScreen: true
    readonly property string zone: "installed"    // where the bumpers count from
    property var shell
    property var game: ({})
    property var askQuit: null              // GuideMenu's questions
    property var askPower: null
    property var askRestart: null
    property var ask: null
    property var frameGen: null             // what the game started with, changed live from here
    property alias settings: emulator
    property alias controls: controls
    readonly property var names: ({ friends: "friends", quickSettings: "quick", achievements: "achievements", controls: "controls", emulator: "quick" })

    function reset() {
        controls.editing = false
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err ? r : null })
        view.open("quick", "resume")
        view.forceActiveFocus()
    }
    function openPart(name) {
        view.open(names[name] || "quick", name === "emulator" ? "settings" : "")
        view.forceActiveFocus()
    }
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (event.key === Qt.Key_Up && !event.isAutoRepeat) { bar.enter(); event.accepted = true }
        else if (event.key === Buttons.lb || event.key === Buttons.rb) {
            if (!event.isAutoRepeat) shell.stepArea(root.zone, event.key === Buttons.lb ? -1 : 1)
            event.accepted = true
        }
    }

    // Nearly solid: the game is only just there behind what is to be read.
    Rectangle { anchors.fill: parent; color: Theme.fade(Theme.background, 0.94); visible: !controls.editing }
    PagesView {
        id: view
        anchors.fill: parent
        visible: !controls.editing
        focus: true
        over: true
        backLeaves: true
        shell: root.shell
        title: root.game.title || ""
        pages: Panes.inGame(!!(root.shell && root.shell.runningAchievements && root.shell.runningAchievements.total))
            .map(p => Object.assign({}, p, { props: Object.assign({}, p.props, p.key === "friends" ? { inGame: true }
                : p.key === "achievements" ? { gameId: root.shell.runningId } : { guide: root }) }))
    }
    TopBar {
        id: bar
        width: parent.width
        visible: !controls.editing
        area: ""        // in none of them: the game is in front
        onLeaving: view.forceActiveFocus()
        onOpened: where => root.shell.openArea(where)
        onPower: root.shell.openPowerMenu()
        onDownloads: root.shell.openDownloads()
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
        ask: root.ask
        function focusMenu() { view.forceActiveFocus() }
        onEditingChanged: if (editing) forceActiveFocus()
    }
}
