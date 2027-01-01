import QtQuick
import Mudos

// In a game, the cross bar comes down over it: the game's own column first,
// then power. B goes back to the game.
FocusScope {
    readonly property bool hasHints: true   // none are wanted (GuideMenu adds none)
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
    Rectangle { anchors.fill: parent; color: Qt.rgba(0.045, 0.045, 0.05, 0.90) }
    XmbBar {
        id: bar
        anchors.fill: parent
        focus: true
        categories: [
            { name: qsTr("Game"), icon: "gamepad", model: [
                { title: qsTr("Resume"), subtitle: () => root.game.title || "", icon: "play", action: () => root.shell.resumeGame() },
                { title: qsTr("Quick settings"), subtitle: "", icon: "gear",
                  action: () => root.shell.openQuickSettings() },
                // Words that change while it is open are read by the row (functions):
                // a new list would send the selection back to the top.
                { title: qsTr("Performance overlay"), subtitle: () => root.shell ? root.shell.perfLevelName() : "", icon: "sparkle", action: () => root.shell.cyclePerfOverlay() },
                { title: qsTr("Friends"), icon: "people",
                  subtitle: root.shell && root.shell.social.unread ? qsTr("%1 new messages").arg(Format.number(root.shell.social.unread))
                          : root.shell && root.shell.friendsOnline ? qsTr("%1 online").arg(Format.number(root.shell.friendsOnline)) : "",
                  action: () => root.shell.openSocial() },
                  root.shell && root.shell.achievementsLine() ? { title: qsTr("Achievements"), subtitle: root.shell.achievementsLine(),
                                                         icon: "star", action: () => root.shell.openAchievements() } : null,
                root.hasFrameGen ? { title: () => root.shell.frameGenText(root.frameGen),
                                  subtitle: () => root.shell.frameGenHint(root.frameGen), icon: "sparkle", action: () => root.nextMultiplier() } : null,
                { title: qsTr("Input type"), subtitle: () => root.shell ? root.shell.gamepadModeName() : "", icon: "pointer",
                  action: () => root.shell.cycleGamepadMode() },
                { title: qsTr("Quit game"), icon: "quit", action: () => root.askQuit() },
            ].filter(x => x) },
            { name: qsTr("Power"), icon: "power", model: [
                root.shell && root.shell.canSuspend ? { title: qsTr("Sleep"), icon: "moon", action: () => root.power("system.sleep") } : null,
                { title: qsTr("Restart"), icon: "restart", action: () => root.power("system.restart") },
                { title: qsTr("Turn off"), icon: "power", action: () => root.power("system.powerOff") },
            ].filter(x => x) },
        ]
        onActivated: (e) => { if (e.action) e.action() }
        onLeave: root.shell.resumeGame()
    }
    XmbClock { anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 48 } }
}
