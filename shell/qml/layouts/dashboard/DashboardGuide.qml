import QtQuick
import Mudos

// In a game: the core with the game in it, and the capsule buttons beside it.
FocusScope {
    readonly property bool hasHints: true   // its own HintBar (GuideMenu adds none)
    id: root
    property var shell
    property var game: ({})
    property var frameGen: null
    property int chosen: 0
    onActiveFocusChanged: if (activeFocus) {
        chosen = 0
        Backend.call("framegen.status", {}, (r, err) => { root.frameGen = !err && r.running ? r : null })
    }
    function nextMultiplier() {
        if (!root.shell.frameGenActive(frameGen)) { root.shell.restartWithFrameGen(frameGen); return }
        const list = frameGen.multipliers, now = frameGen.running.settings.multiplier
        Backend.call("framegen.set", { multiplier: list[(list.indexOf(now) + 1) % list.length] }, (r, err) => {
            if (err) root.shell.toast(err, "bad"); else root.frameGen = r
        })
    }
    readonly property var items: [
        { text: "Resume", action: () => root.shell.resumeGame() },
        { text: "Quick settings", action: () => root.shell.openQuickSettings() },
        { text: "Overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"), action: () => root.shell.cyclePerfOverlay() },
        { text: "Friends" + (root.shell && root.shell.social.unread ? " (" + root.shell.social.unread + " new)" : ""), action: () => root.shell.openSocial() },
        root.shell && root.shell.achievementsLine() ? { text: "Achievements: " + root.shell.achievementsLine(), action: () => root.shell.openAchievements() } : null,
        root.frameGen ? { text: root.shell.frameGenText(root.frameGen).replace("Frame generation:", "Frame gen"), action: () => root.nextMultiplier() } : null,
        { text: "Mode: " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"), action: () => root.shell.cycleGamepadMode() },
        { text: "Quit game", action: () => root.shell.quitGame() },
    ].filter(x => x)

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.resumeGame(); event.accepted = true }
        else if (event.key === Qt.Key_Up) { chosen = Math.max(0, chosen - 1); event.accepted = true }
        else if (event.key === Qt.Key_Down) { chosen = Math.min(items.length - 1, chosen + 1); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) { items[chosen].action(); event.accepted = true }
    }

    Rectangle { anchors.fill: parent; color: Qt.rgba(0.01, 0.03, 0.06, 0.8) }
    DashboardOrb {
        x: parent.width * 0.24 - width / 2
        y: parent.height * 0.5 - height / 2
        game: root.game && root.game.art ? root.game : null
    }
    Text {
        x: parent.width * 0.24 - width / 2
        y: parent.height * 0.5 + 250
        width: 600
        horizontalAlignment: Text.AlignHCenter
        text: root.game.title || ""
        color: "#d8e1ea"
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textLarge
        font.weight: Font.Bold
        wrapMode: Text.WordWrap
    }
    Repeater {
        model: root.items
        DashboardPod {
            required property var modelData
            required property int index
            readonly property real d: index - (root.items.length - 1) / 2
            x: 900 - Math.abs(d) * Math.abs(d) * 26
            // Pods step closer when there are many, so the ends stay on screen (FB-01).
            y: root.height / 2 - height / 2 + d * Math.min(128, (root.height - 240 - height) / Math.max(1, root.items.length - 1))
            text: modelData.text
            chosen: root.chosen === index
        }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back to game" }, { button: "guide", text: "Hold: Power" }]
    }
}
