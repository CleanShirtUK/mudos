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
        if (loader.item) Qt.callLater(() => loader.item.forceActiveFocus())
    }
    function openSubPanel(name) {
        subPanel = name
        if (name === "friends") Qt.callLater(() => { if (friendsLoader.item) { friendsLoader.item.reset(); friendsLoader.item.forceActiveFocus() } })
        else if (name === "quickSettings") Qt.callLater(() => { if (quickLoader.item) { quickLoader.item.reset(); quickLoader.item.forceActiveFocus() } })
    }
    function closeSubPanel() {
        subPanel = ""
        if (loader.item) Qt.callLater(() => loader.item.forceActiveFocus())
    }

    // Liquid: the Guide and Quick settings share one side sheet (SideSheet).
    // Drawn here, it stays put as one changes to the other; only what is on
    // it changes over.
    readonly property bool liquid: Theme.layout === "liquid"
    SideSheet {
        visible: root.liquid && (root.subPanel === "" || root.subPanel === "quickSettings")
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
}
