import QtQuick
import Mudos

// In a game, the cross bar comes down over it: the game's own column first,
// then power. B goes back to the game.
FocusScope {
    readonly property bool hasHints: true   // its own HintBar (GuideMenu adds none)
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
    onActiveFocusChanged: if (activeFocus) {
        bar.closeAll(); bar.cat = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function nextMultiplier() {
        if (!root.shell.frameGenActive(frameGen)) { root.shell.restartWithFrameGen(frameGen); return }
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: list[(list.indexOf(now) + 1) % list.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    function power(method) { Backend.call(method, {}, (r, error) => { if (error) shell.toast(error, "bad") }) }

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
                { title: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"),
                  subtitle: "A cycles detail views live", icon: "sparkle", action: () => root.shell.cyclePerfOverlay() },
                { title: "Friends", icon: "people",
                  subtitle: root.shell && root.shell.social.unread ? root.shell.social.unread + " new messages"
                          : root.shell && root.shell.friendsOnline ? root.shell.friendsOnline + " online" : "Chat, invite, join",
                  action: () => root.shell.openSocial() },
                  root.shell && root.shell.achievementsLine() ? { title: "Achievements", subtitle: root.shell.achievementsLine(),
                                                         icon: "star", action: () => root.shell.openAchievements() } : null,
                root.frameGen ? { title: root.shell.frameGenText(root.frameGen),
                                  subtitle: root.shell.frameGenHint(root.frameGen), icon: "sparkle", action: () => root.nextMultiplier() } : null,
                { title: "Gamepad mode: " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"),
                  subtitle: "A cycles controller profiles", icon: "pointer",
                  action: () => root.shell.cycleGamepadMode() },
                { title: "Quit game", icon: "quit", action: () => root.shell.quitGame() },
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
