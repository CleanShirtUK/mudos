import QtQuick
import Mudos

// What the Guide offers in a game, for the layouts that show it as a list:
// the same rows in the same order for every game, each with how it stands,
// greyed where one does not apply. Drawn by the layout's Guide.
Item {
    id: rows
    visible: false
    property var shell
    property var askQuit: null      // GuideMenu's question
    property var frameGen: null     // what the game started with, changed live from here
    function refresh() {
        Backend.call("framegen.status", {}, (r, err) => { rows.frameGen = !err && r.running ? r : null })
    }
    readonly property var items: {
        const s = shell
        if (!s) return []
        const unread = s.social.unread || 0
        const a = s.runningAchievements
        const fg = frameGen
        return [
            { text: qsTr("Resume"), icon: "play", action: () => s.resumeGame() },
            { text: qsTr("Friends"), icon: "people",
              detail: unread ? qsTr("%1 new").arg(Format.number(unread)) : qsTr("%1 online").arg(Format.number(s.friendsOnline)), action: () => s.openSocial() },
            a && a.total
                ? { text: qsTr("Achievements"), icon: "trophy", detail: qsTr("%1 of %2").arg(Format.number(a.unlocked)).arg(Format.number(a.total)), action: () => s.openAchievements() }
                : { text: qsTr("Achievements"), icon: "trophy", detail: qsTr("None"), enabled: false },
            { text: qsTr("Controls"), icon: "gamepad", action: () => s.openGameControls() },
            s.emulatorRows.length
                ? { text: qsTr("Game settings"), icon: "tools", action: () => s.openEmulatorSettings() }
                : { text: qsTr("Game settings"), icon: "tools", detail: qsTr("None"), enabled: false },
            { text: qsTr("Performance overlay"), icon: "speed", detail: s.perfLevelName(), action: () => s.cyclePerfOverlay() },
            fg ? { text: qsTr("Frame generation"), icon: "split",
                   detail: Busy.on("framegen") ? Busy.text("framegen") : s.frameGenActive(fg) ? Format.number(fg.running.settings.multiplier) + "\u00d7" : qsTr("Off"),
                   action: () => s.nextMultiplier(fg, r => rows.frameGen = r) }
               : { text: qsTr("Frame generation"), icon: "split", detail: qsTr("Not used"), enabled: false },
            { text: qsTr("Web browser"), icon: "globe", action: () => s.openBrowser() },
            { text: qsTr("Quick settings"), icon: "gear", action: () => s.openQuickSettings() },
            { text: qsTr("Power"), icon: "power", action: () => s.openPowerMenu() },
            { text: qsTr("Quit game"), icon: "quit", danger: true, action: () => rows.askQuit ? rows.askQuit() : s.quitGame() },
        ]
    }
}
