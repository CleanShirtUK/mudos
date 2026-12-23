import QtQuick
import Mudos

// In a game: the side sheet (SideSheet, as Quick settings) with the game's
// name and its choices as rows like a game page's: what each is, how it
// stands, and the same rows for every game, greyed where one does not apply.
// The sheet's frame is GuideMenu's, so going to Quick settings and back only
// changes what is on it.
FocusScope {
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
    readonly property bool hasHints: true    // GuideMenu leaves its own off
    onActiveFocusChanged: if (activeFocus) {
        list.currentIndex = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function nextMultiplier() {
        if (!root.shell.frameGenActive(frameGen)) { root.shell.restartWithFrameGen(frameGen); return }
        const l = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: l[(l.indexOf(now) + 1) % l.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    readonly property var items: {
        const s = root.shell
        if (!s) return []
        const unread = s.social.unread || 0
        const ach = s.achievementsLine()
        const fg = root.frameGen
        return [
            { text: qsTr("Resume"), subtitle: qsTr("Back to the game"), action: () => s.resumeGame() },
            s.emulatorRows.length
                ? { text: qsTr("Game settings"), subtitle: qsTr("This game's emulator options"), action: () => s.openEmulatorSettings() }
                : { text: qsTr("Game settings"), subtitle: qsTr("None for this game"), enabled: false },
            { text: qsTr("Quick settings"), subtitle: qsTr("Volume, brightness, Wi-Fi and power"), action: () => s.openQuickSettings() },
            { text: qsTr("Performance overlay"), detail: s.perfLevelName(), action: () => s.cyclePerfOverlay() },
            { text: qsTr("Friends"), subtitle: s.friendsOnline === 1 ? qsTr("1 online") : qsTr("%1 online").arg(s.friendsOnline),
              detail: unread ? qsTr("%1 new").arg(unread) : "", action: () => s.openSocial() },
            ach ? { text: qsTr("Achievements"), subtitle: ach, action: () => s.openAchievements() }
                : { text: qsTr("Achievements"), subtitle: qsTr("None for this game"), enabled: false },
            fg ? { text: qsTr("Frame generation"), subtitle: s.frameGenHint(fg),
                   detail: s.frameGenActive(fg) ? fg.running.settings.multiplier + "\u00d7" : qsTr("Off"), action: () => root.nextMultiplier() }
               : { text: qsTr("Frame generation"), subtitle: qsTr("Not available for this game"), enabled: false },
            { text: qsTr("Controls"), subtitle: qsTr("This game's buttons"), action: () => s.openGameControls() },
            { text: qsTr("Quit game"), danger: true, action: () => s.quitGame() },
        ]
    }
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
    }
    SideSheet {
        drawFrame: false
        title: root.game.title || ""
        subtitle: qsTr("Paused")
        hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back to game") },
                { button: "guide", text: qsTr("Hold: Power") }]
        MenuList {
            id: list
            anchors.fill: parent
            focus: true
            backed: false
            items: root.items
            // Every choice fits on the sheet, never scrolled (FB-01).
            rowHeight: Math.max(56, Math.min(84, Math.floor((height - spacing * (items.length - 1)) / Math.max(1, items.length))))
        }
    }
}
