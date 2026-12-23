import QtQuick
import Mudos

// In a game: a tall slab of glass at the left over the picture, with the
// game's name and its choices on a lens that flows between them.
FocusScope {
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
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
    readonly property var items: [
        { text: "Resume", action: () => root.shell.resumeGame() },
        root.shell && root.shell.emulatorRows.length ? { text: "Game settings", action: () => root.shell.openEmulatorSettings() } : null,
        { text: "Quick settings", action: () => root.shell.openQuickSettings() },
        { text: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"), action: () => root.shell.cyclePerfOverlay() },
        { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
        root.shell && root.shell.achievementsLine() ? { text: "Achievements: " + root.shell.achievementsLine(), action: () => root.shell.openAchievements() } : null,
        root.frameGen ? { text: root.shell.frameGenText(root.frameGen), action: () => root.nextMultiplier() } : null,
        { text: "Controls", action: () => root.shell.openGameControls() },
        { text: "Quit game", action: () => root.shell.quitGame() },
    ].filter(x => x)
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) { root.items[list.currentIndex].action(); event.accepted = true }
    }
    LiquidGlass {
        x: 40; y: 40
        width: 640; height: parent.height - 80
        radius: 48
        frost: 10
        tint: Qt.rgba(0, 0, 0, 0.25)
    }
    Text {
        id: titleText
        x: 96; y: 110; width: 530
        maximumLineCount: 2
        elide: Text.ElideRight
        text: root.game.title || ""
        color: "white"; font.family: Theme.displayFont; font.pixelSize: Theme.textTitle; font.weight: Font.Bold
        wrapMode: Text.WordWrap
    }
    ListView {
        id: list
        focus: true
        x: 80; y: titleText.y + titleText.height + 40
        width: 560; height: Math.min(contentHeight, room)
        // Every choice fits on the glass, never scrolled or cut (FB-01).
        readonly property real room: parent.height - y - 72
        readonly property real rowH: Math.max(56, Math.min(84, Math.floor((room - spacing * (count - 1)) / Math.max(1, count))))
        model: root.items
        interactive: false
        keyNavigationEnabled: true
        spacing: 8
        highlightFollowsCurrentItem: false
        highlight: FlowLens {
            target: list.currentItem
            live: !!list.currentItem
            handoff: false
            refraction: 50
            tint: Theme.fade(Theme.accent, 0.3)
        }
        delegate: Item {
            required property var modelData
            width: list.width; height: list.rowH
            Text {
                anchors { left: parent.left; right: parent.right; rightMargin: 24; leftMargin: 34; verticalCenter: parent.verticalCenter }
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                text: parent.modelData.text
                color: "white"; font.family: Theme.font; font.pixelSize: Theme.textBody; font.weight: Font.DemiBold
            }
        }
    }
}
