import QtQuick
import Mudos

// In a game, the cross bar comes down over it: the game's own column first,
// then power. B goes back to the game.
FocusScope {
    readonly property bool hasHints: true   // its own HintBar (GuideMenu adds none)
    id: root
    property var shell
    property var askQuit: () => shell.quitGame()   // GuideMenu's question
    property var game: ({})
    property var frameGen: null
    readonly property bool hasFrameGen: !!frameGen
    onActiveFocusChanged: if (activeFocus) {
        bar.closeAll(); bar.cat = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function nextMultiplier() { root.shell.nextMultiplier(frameGen, r => root.frameGen = r) }
    function power(method) { shell.power(method) }

    // Over a bright game the menu needs a near-solid backing: the labels sit
    // without boxes of their own.
    Rectangle { anchors.fill: parent; color: Theme.fade(Qt.darker(Theme.accent, 5), 0.93) }
    XmbBar {
        id: bar
        anchors.fill: parent
        focus: true
        categories: [
            { name: root.game.title || "Game", icon: "gamepad", model: [
                { title: "Resume", icon: "play", action: () => root.shell.resumeGame() },
                { title: "Quick settings", subtitle: "Wi-Fi, Bluetooth, Audio & toggles", icon: "gear",
                  action: () => root.shell.openQuickSettings() },
                // Words that change while it is open are read by the row (functions):
                // a new list would send the selection back to the top.
                { title: () => "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"),
                  subtitle: "A cycles detail views live", icon: "sparkle", action: () => root.shell.cyclePerfOverlay() },
                { title: "Friends", icon: "people",
                  subtitle: root.shell && root.shell.social.unread ? root.shell.social.unread + " new messages"
                          : root.shell && root.shell.friendsOnline ? root.shell.friendsOnline + " online" : "Chat, invite, join",
                  action: () => root.shell.openSocial() },
                  root.shell && root.shell.achievementsLine() ? { title: "Achievements", subtitle: root.shell.achievementsLine(),
                                                         icon: "star", action: () => root.shell.openAchievements() } : null,
                root.hasFrameGen ? { title: () => root.shell.frameGenText(root.frameGen),
                                  subtitle: () => root.shell.frameGenHint(root.frameGen), icon: "sparkle", action: () => root.nextMultiplier() } : null,
                { title: () => qsTr("Controller type") + ": " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"),
                  subtitle: "A cycles controller profiles", icon: "pointer",
                  action: () => root.shell.cycleGamepadMode() },
                { title: "Quit game", icon: "quit", action: () => root.askQuit() },
            ].filter(x => x) },
            { name: "Power", icon: "power", model: [
                root.shell && root.shell.canSuspend ? { title: "Sleep", icon: "moon", action: () => root.power("system.sleep") } : null,
                { title: "Restart", icon: "restart", action: () => root.power("system.restart") },
                { title: "Turn off", icon: "power", action: () => root.power("system.powerOff") },
            ].filter(x => x) },
        ]
        onActivated: (e) => { if (e.action) e.action() }
        onLeave: root.shell.resumeGame()
    }
    XmbClock { anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 64 } }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back to game" }, { button: "guide", text: "Hold: Power" }]
    }
}
