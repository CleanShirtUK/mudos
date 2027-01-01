import QtQuick
import Mudos

// The in-game menu, drawn by gamescope over the (frozen) game, in the theme's
// layout (Theme.part("Guide")), plus compact in-overlay sub-panels (Friends,
// Quick Settings) so the player never leaves the overlay to reach full Home.
FocusScope {
    id: root
    property var shell
    property var game: ({})
    // "" | "friends" | "quickSettings" | "achievements"
    property string subPanel: ""

    function reset() {
        subPanel = ""
        quitting.visible = false
        if (Theme.panes && loader.item) { loader.item.reset(); Qt.callLater(() => loader.item.forceActiveFocus()); return }
        if (loader.item) Qt.callLater(() => loader.item.forceActiveFocus())
    }
    function openSubPanel(name) {
        if (Theme.panes && loader.item) { loader.item.openPart(name); return }   // one menu: its categories
        subPanel = name
        if (name === "friends") Qt.callLater(() => { if (friendsLoader.item) { friendsLoader.item.reset(); friendsLoader.item.forceActiveFocus() } })
        else if (name === "quickSettings") Qt.callLater(() => { if (quickLoader.item) { quickLoader.item.reset(); quickLoader.item.forceActiveFocus() } })
    }
    // Quitting loses what the game has not saved: asked first, in every layout.
    function askQuit() {
        quitting.ask(qsTr("Quit %1?").arg(root.game.title || qsTr("the game")), qsTr("Anything you have not saved in the game is lost."),
                     qsTr("Quit game"), () => root.shell.quitGame())
    }
    function askPower(name, go) {
        quitting.ask(qsTr("%1?").arg(name), qsTr("Anything you have not saved in the game is lost."), name, go)
    }
    // Turning frame generation on restarts the game.
    function askRestart(onYes) {
        quitting.ask(qsTr("Turn on frame generation?"), qsTr("The game restarts to turn it on. Anything you have not saved in the game is lost."),
                     qsTr("Turn on and restart"), onYes)
    }
    function closeSubPanel() {
        subPanel = ""
        if (loader.item) Qt.callLater(() => loader.item.forceActiveFocus())
    }

    Loader {
        id: loader
        anchors.fill: parent
        visible: root.subPanel === ""
        focus: root.subPanel === ""
        source: Theme.part("Guide")
        onLoaded: {
            item.shell = Qt.binding(() => root.shell)
            item.game = Qt.binding(() => root.game || ({}))
            item.askQuit = root.askQuit
            if (Theme.panes) { item.askPower = root.askPower; item.askRestart = root.askRestart; item.ask = quitting.ask; item.reset() }
            item.focus = true
            if (root.activeFocus && root.subPanel === "") item.forceActiveFocus()
        }
    }

    // The buttons, as on every other screen (unless the layout draws its own).
    HintBar {
        visible: root.subPanel === "" && !(loader.item && loader.item.hasHints)
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back to game" }, { button: "guide", text: "Hold: Power" }]
    }

    Loader {
        anchors.fill: parent
        active: root.subPanel === "emulator"
        focus: active
        sourceComponent: EmulatorOverlay {
            shell: root.shell
            onClosed: root.closeSubPanel()
        }
        onLoaded: item.forceActiveFocus()
    }

    Loader {
        id: controlsLoader
        anchors.fill: parent
        active: root.subPanel === "controls"
        focus: active
        sourceComponent: GameControlsOverlay {
            shell: root.shell
            gameTitle: root.game.title || ""
            onClosed: root.closeSubPanel()
        }
        onLoaded: item.focusMenu()
    }

    Loader {
        id: friendsLoader
        anchors.fill: parent
        active: root.subPanel === "friends"
        visible: active
        focus: active
        sourceComponent: Component {
            FriendsOverlay {
                shell: root.shell
                onClosed: root.closeSubPanel()
            }
        }
        onLoaded: { item.reset(); item.forceActiveFocus() }
    }

    Loader {
        id: achievementsLoader
        anchors.fill: parent
        active: root.subPanel === "achievements"
        visible: active
        focus: active
        sourceComponent: Component {
            AchievementsOverlay {
                shell: root.shell
                gameId: root.shell ? root.shell.runningId : ""
                onClosed: root.closeSubPanel()
            }
        }
        onLoaded: { item.reset(); item.forceActiveFocus() }   // made anew each time it opens
    }

    Loader {
        id: quickLoader
        anchors.fill: parent
        active: root.subPanel === "quickSettings"
        visible: active
        focus: active
        source: Qt.resolvedUrl("QuickSettingsOverlay.qml")
        onLoaded: {
            item.shell = Qt.binding(() => root.shell)
            item.closed.connect(root.closeSubPanel)
            if (item.reset) item.reset()
            item.forceActiveFocus()
        }
    }
    ConfirmDialog { id: quitting; anchors.fill: parent; returnFocus: loader.item }
}
